"""词库导入: 读回本程序导出的 JSON(无损)和 CSV, 按「保留本地、只补空字段」合并。

合并规则(用户确认过, 改动前先问):
- 文件里有、本地没有的词 → 新增, 保留文件里的收藏时间。
- 本地已有的词 → 本地释义一律不动; 本地为空的字段(例句、例句译文、来源引擎)用文件里的值补上。
- 文件里没有、本地有的词 → 不动。手动传文件的同步模式下不做删除, 也就不需要删除记录(墓碑)。

"同一个词"按 word_key 判断(词头小写)。CSV 导出的是展示形态, 旧版中文词条
"收获"在 CSV 里写成 harvest; 为了不导入出重复词条, 这里也按展示词头再对一次。

导入文件来自外部(别的电脑、手机、手工编辑), 一律当作不可信输入:
大小有上限, 字段逐个校验, 坏行跳过并计数, 不让一行坏数据拖垮整批。
"""
from datetime import datetime
from pathlib import Path
import csv
import io
import json

from vocabulary_entry import english_word
from vocabulary_export import CSV_HEADER, JSON_FORMAT, JSON_VERSION, _FORMULA_PREFIX

MAX_FILE_BYTES = 20 * 1024 * 1024     # 20MB 约合二十万词条, 远超个人词库; 防止误选大文件卡死界面
MAX_FIELD_CHARS = 4000                # 单字段上限, 比任何真实释义 / 例句都长
SUPPORTED_SUFFIXES = (".json", ".csv")

# CSV 表头别名: 本程序导出的中文表头, 以及手工整理时常见的英文表头
_CSV_COLUMNS = {
    "word": ("单词", "word", "Word"),
    "meaning": ("释义", "meaning", "Meaning", "translation"),
    "example": ("例句", "example", "Example"),
    "example_translation": ("例句译文", "example_translation", "Example Translation"),
    "created_at": ("收藏时间", "created_at", "Created"),
}


class ImportFormatError(ValueError):
    """整个文件不能导入(格式不认识 / 版本太新 / 太大)。单行问题不抛这个, 而是计入 skipped。"""


def import_file_filter() -> str:
    return "词库文件 (*.json *.csv);;JSON 备份 (*.json);;CSV 表格 (*.csv)"


def _text(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("字段不是文本")
    value = value.strip()
    if len(value) > MAX_FIELD_CHARS:
        raise ValueError("字段过长")
    return value


def _timestamp(value) -> str:
    """规范成数据库里的格式(无时区, 精确到秒); 认不出就用当前时间, 不因时间坏掉丢整条词。"""
    try:
        parsed = datetime.fromisoformat(_text(value))
    except (ValueError, TypeError):
        return datetime.now().isoformat(timespec="seconds")
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)   # 手机端可能带时区, 换算成本机时间
    return parsed.isoformat(timespec="seconds")


def _item(word, meaning, example="", example_translation="", engine="", created_at="",
          allow_legacy=False) -> dict:
    word, meaning = _text(word), _text(meaning)
    normalized = english_word(word)
    if normalized:
        word = normalized
    elif not (allow_legacy and word):
        # CSV / 手工数据只收英文单词, 与"收藏"按钮同一条规则;
        # JSON 是本程序的无损备份, 里面可能有旧版中文词头, 原样还原。
        raise ValueError("词头不是英文单词")
    if not meaning:
        raise ValueError("缺少释义")
    return {
        "word_key": word.casefold(), "word": word, "meaning": meaning,
        "example": _text(example), "example_translation": _text(example_translation),
        "engine": _text(engine), "created_at": _timestamp(created_at),
    }


def parse_json(data: bytes) -> tuple:
    """返回 (词条列表, 跳过条数)。"""
    try:
        document = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ImportFormatError(f"不是有效的 JSON 文件: {e}") from e
    if not isinstance(document, dict) or document.get("format") != JSON_FORMAT:
        raise ImportFormatError("这个 JSON 不是翻译助手导出的词库文件")
    version = document.get("version")
    if not isinstance(version, int) or version < 1:
        raise ImportFormatError("词库文件缺少版本号")
    if version > JSON_VERSION:
        # 新版本可能改了字段含义; 宁可拒绝, 也不按旧理解把数据导歪
        raise ImportFormatError(f"文件来自更新版本(格式 v{version}), 请先升级翻译助手")
    entries = document.get("entries")
    if not isinstance(entries, list):
        raise ImportFormatError("词库文件缺少 entries 列表")
    items, skipped = [], 0
    for entry in entries:
        try:
            if not isinstance(entry, dict):
                raise ValueError("词条不是对象")
            items.append(_item(entry.get("word"), entry.get("meaning"), entry.get("example"),
                               entry.get("example_translation"), entry.get("engine"),
                               entry.get("created_at"), allow_legacy=True))
        except ValueError:
            skipped += 1
    return items, skipped


def _decode_csv(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Excel 中文版"另存为 CSV"默认是 GBK; 两种都不是才报错
        try:
            return data.decode("gbk")
        except UnicodeDecodeError as e:
            raise ImportFormatError("CSV 编码无法识别, 请另存为 UTF-8 后再导入") from e


def _unsafe_cell(value: str) -> str:
    """撤销导出时加的防公式前缀: 只去掉 "'" 后面紧跟公式字符的那一个引号。"""
    if value.startswith("'") and value[1:].startswith(_FORMULA_PREFIX):
        return value[1:]
    return value


def parse_csv(data: bytes) -> tuple:
    reader = csv.reader(io.StringIO(_decode_csv(data), newline=""))
    header = next(reader, None)
    if header is None:
        raise ImportFormatError("CSV 文件是空的")
    header = [cell.strip() for cell in header]
    index = {}
    for field, names in _CSV_COLUMNS.items():
        for name in names:
            if name in header:
                index[field] = header.index(name)
                break
    if "word" not in index or "meaning" not in index:
        raise ImportFormatError(f"CSV 第一行必须是表头, 至少包含「{CSV_HEADER[0]}」和「{CSV_HEADER[1]}」两列")
    items, skipped = [], 0
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue                                     # Excel 末尾常带空行, 不算坏行
        cell = {field: _unsafe_cell(row[i]) if i < len(row) else "" for field, i in index.items()}
        try:
            items.append(_item(cell["word"], cell["meaning"], cell.get("example", ""),
                               cell.get("example_translation", ""), "", cell.get("created_at", "")))
        except ValueError:
            skipped += 1
    return items, skipped


def read_import_file(path) -> tuple:
    path = Path(path)
    suffix = path.suffix.casefold()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ImportFormatError(f"只支持导入 JSON 和 CSV, 不支持 {suffix or '无后缀文件'}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ImportFormatError("文件超过 20MB, 不像是词库文件")
    data = path.read_bytes()
    return parse_json(data) if suffix == ".json" else parse_csv(data)


def import_vocabulary(store, path) -> dict:
    """读文件并合并进词库。返回 {added, filled, unchanged, skipped}。

    文件级错误(ImportFormatError / OSError)直接抛出, 词库一行都不改;
    数据库写入在 store.merge_entries 里是一个事务, 中途失败整批回滚。
    """
    items, skipped = read_import_file(path)
    result = store.merge_entries(items)
    result["skipped"] = skipped + result.pop("duplicates", 0)
    return result
