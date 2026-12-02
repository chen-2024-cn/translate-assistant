"""词库导出: 把全部词条写成 CSV(Excel/Anki 可直接打开)或纯文本。

只读词库, 不改数据库。导出的是用户在词库窗口里看到的样子:
旧中文词条按 display_entry() 的规则换成英文词头 + 中文释义, 与列表显示一致。
"""
from datetime import datetime
from pathlib import Path
import csv
import io
import os
import tempfile

from vocabulary_entry import display_entry

CSV_HEADER = ("单词", "释义", "例句", "例句译文", "收藏时间")
# Excel 把以这些字符开头的单元格当公式执行(CSV 注入, OWASP: CSV Injection)。
# 释义来自第三方翻译接口, 不是用户亲手输入的, 不能假设它永远不以 "=" 开头。
_FORMULA_PREFIX = ("=", "+", "-", "@", "\t", "\r")


def export_rows(entries) -> list:
    """把 store.search() 的行转成 (单词, 释义, 例句, 例句译文, 收藏时间)。"""
    rows = []
    for entry in entries:
        shown = display_entry(entry)
        rows.append((
            shown["display_word"] or shown["word"],
            shown["chinese_meaning"],
            entry.get("example", "") or "",
            entry.get("example_translation", "") or "",
            entry.get("created_at", "") or "",
        ))
    return rows


def _safe_cell(value: str) -> str:
    return "'" + value if value.startswith(_FORMULA_PREFIX) else value


def render_csv(rows) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")  # RFC 4180 行尾; 字段内换行由引号保护
    writer.writerow(CSV_HEADER)
    for row in rows:
        writer.writerow([_safe_cell(cell) for cell in row])
    return buffer.getvalue()


def render_text(rows) -> str:
    """便于打印/背诵: 每个词一段, 释义保留原有换行。"""
    blocks = [f"我的词库 · 共 {len(rows)} 个词条 · 导出于 "
              f"{datetime.now().isoformat(sep=' ', timespec='seconds')}"]
    for word, meaning, example, translation, _ in rows:
        lines = [word, meaning]
        if example:
            lines.append(f"例: {example}")
            if translation:
                lines.append(f"    {translation}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def export_vocabulary(store, path) -> int:
    """导出全部词条到 path(.txt 为纯文本, 其余按 CSV), 返回导出条数。

    原子写: 先写同目录临时文件再 os.replace, 中途失败(磁盘满/文件被 Excel 占用)
    不会留下半个文件, 也不会冲掉用户上一次成功导出的结果。
    """
    path = Path(path)
    rows = export_rows(store.search())
    content = render_text(rows) if path.suffix.casefold() == ".txt" else render_csv(rows)
    # utf-8-sig: 带 BOM, 否则 Excel 按 GBK 打开 CSV, 中文释义全是乱码(mojibake)
    data = content.encode("utf-8-sig")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".export-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return len(rows)
