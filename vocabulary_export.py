"""词库导出: 一份词库数据, 多种格式。

格式分两类, 用途不同:
- 交换格式 JSON: 无损, 原样带走数据库里的每个字段, 给桌面端 / 将来的 Android 端互相导入。
  它是唯一的同步载体, 结构见 JSON_FORMAT / JSON_VERSION 与 README「词库文件格式」。
- 阅读格式 Excel / CSV / Markdown / HTML / Anki / TXT: 给人看或给别的软件用,
  按词库窗口里看到的样子输出(旧中文词条经 display_entry() 换成英文词头 + 中文释义)。

所有格式都只读词库, 不改数据库; 顺序与词库列表一致(收藏时间, 最新在前)。
写文件统一走 _atomic_write: 先写同目录临时文件再 os.replace, 中途失败不留半个文件。
"""
from datetime import datetime
from html import escape as html_escape
from pathlib import Path
import csv
import io
import json
import os
import re
import tempfile

from vocabulary_entry import display_entry

JSON_FORMAT = "translate-assistant.vocabulary"
JSON_VERSION = 1

CSV_HEADER = ("单词", "释义", "例句", "例句译文", "收藏时间")
# Excel 把以这些字符开头的单元格当公式执行(CSV 注入, OWASP: CSV Injection)。
# 释义来自第三方翻译接口, 不是用户亲手输入的, 不能假设它永远不以 "=" 开头。
_FORMULA_PREFIX = ("=", "+", "-", "@", "\t", "\r")

# 后缀 -> (格式键, 保存对话框里的说明)。顺序即对话框下拉顺序, 第一个是默认格式。
FORMATS = {
    ".xlsx": ("xlsx", "Excel 表格"),
    ".csv": ("csv", "CSV 表格(WPS / Numbers / 通用)"),
    ".md": ("markdown", "Markdown 单词本(Obsidian / Typora)"),
    ".html": ("html", "网页单词本(浏览器打开, 可打印成 PDF)"),
    ".tsv": ("anki", "Anki 制卡文件"),
    ".json": ("json", "JSON 备份 / 同步(可再导入)"),
    ".txt": ("text", "纯文本"),
}


def file_filter() -> str:
    """QFileDialog 的过滤串, 每种格式一项。"""
    return ";;".join(f"{label} (*{suffix})" for suffix, (_, label) in FORMATS.items())


def format_for(path) -> str:
    suffix = Path(path).suffix.casefold()
    if suffix not in FORMATS:
        raise ValueError(f"不支持的导出格式: {suffix or '(无后缀)'}, 可选 {' '.join(FORMATS)}")
    return FORMATS[suffix][0]


# ── 数据准备 ──────────────────────────────────────────────────

def export_rows(entries) -> list:
    """把 store.search() 的行转成阅读用的 (单词, 释义, 例句, 例句译文, 收藏时间)。"""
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


def _date(created_at: str) -> str:
    return (created_at or "")[:10]   # ISO 时间取日期部分; 阅读格式不需要精确到秒


def _now() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


# 释义里的分隔行(实测真实词库: 词典释义与机翻译文之间夹一行 "————")
_SEPARATOR_LINE = re.compile(r"^[-—–_=─]{2,}$")


def _meaning_groups(meaning: str) -> list:
    """按分隔行把释义拆成若干组, 每组是非空行列表。分隔行本身不是释义, 不输出成列表项。"""
    groups = [[]]
    for line in (meaning or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if _SEPARATOR_LINE.fullmatch(line):
            if groups[-1]:
                groups.append([])
        else:
            groups[-1].append(line)
    return [group for group in groups if group]


# ── 交换格式 ──────────────────────────────────────────────────

def render_json(entries) -> str:
    """无损导出: 字段取数据库原值, 不做 display_entry 转换(那是展示规则, 不是数据)。

    - id: 数据库主键 word_key(词头小写), 两端靠它判断"是不是同一个词"。
    - updated_at: 桌面端目前不单独记修改时间, 暂与 created_at 相同。字段先占位,
      将来做自动同步时由库表提供真实值, 文件格式不必升版本。
    """
    items = [{
        "id": entry["word_key"],
        "word": entry["word"],
        "meaning": entry["meaning"],
        "example": entry.get("example", "") or "",
        "example_translation": entry.get("example_translation", "") or "",
        "engine": entry.get("engine", "") or "",
        "created_at": entry["created_at"],
        "updated_at": entry["created_at"],
    } for entry in entries]
    document = {
        "format": JSON_FORMAT,
        "version": JSON_VERSION,
        "app": "TranslateAssistant",
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "count": len(items),
        "entries": items,
    }
    # ensure_ascii=False: 中文原样可读; indent=2: 打开就能看懂, 体积代价可忽略
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


# ── 表格类 ────────────────────────────────────────────────────

def _safe_cell(value: str) -> str:
    return "'" + value if value.startswith(_FORMULA_PREFIX) else value


def render_csv(rows) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")  # RFC 4180 行尾; 字段内换行由引号保护
    writer.writerow(CSV_HEADER)
    for row in rows:
        writer.writerow([_safe_cell(cell) for cell in row])
    return buffer.getvalue()


def render_xlsx(rows) -> bytes:
    """真正的 Excel 文件: 表头加粗着色、冻结首行、列宽、自动换行、隔行底色、筛选按钮。"""
    from openpyxl import Workbook          # 只在导出 Excel 时加载, 不拖慢启动
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "我的词库"
    ws.append(("序号",) + CSV_HEADER)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="4F6BED")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    stripe = PatternFill("solid", fgColor="F4F6FD")
    line = Border(bottom=Side(style="thin", color="D0D4E4"))
    for index, (word, meaning, example, translation, created_at) in enumerate(rows, 1):
        ws.append((index, word, meaning, example, translation, _date(created_at)))
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                # openpyxl 会把 "=" 开头的字符串写成公式; 强制文本类型, 比加 ' 前缀更干净
                cell.data_type = "s"
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            cell.border = line
            if index % 2 == 0:
                cell.fill = stripe
        ws.cell(ws.max_row, 2).font = Font(bold=True, color="1E3A8A")
    for column, width in zip("ABCDEF", (6, 18, 46, 40, 30, 12)):
        ws.column_dimensions[column].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def render_anki(rows) -> str:
    """Anki「导入文件」可直接识别的制表符文本: 正面单词, 背面释义 + 例句(HTML)。

    文件头的 #separator / #html / #columns 是 Anki 2.1.55+ 的导入指令,
    用户不必手动选分隔符; 第三列是标签, 导入后可按「翻译助手」筛出这批卡。
    """
    def field(text: str) -> str:
        text = html_escape(text).replace("\t", " ")
        return "<br>".join(text.splitlines())

    lines = ["#separator:tab", "#html:true", "#columns:Front\tBack\tTags", "#tags column:3"]
    for word, meaning, example, translation, _ in rows:
        back = field(meaning)
        if example:
            back += f"<br><br><i>{field(example)}</i>"
            if translation:
                back += f"<br>{field(translation)}"
        lines.append(f"{field(word)}\t{back}\t翻译助手")
    return "\n".join(lines) + "\n"


# ── 阅读类 ────────────────────────────────────────────────────

# 行内会被渲染的字符: 释义里的 "*" "_" "|" "<" 不该变成斜体 / 表格 / 标签
_MD_INLINE = re.compile(r"([\\`*_\[\]<>|])")
# 行首会被当成标题 / 列表 / 引用的写法, 只在行首转义, 原文件仍然好读
_MD_LINE_START = re.compile(r"^(\s*)([#>+\-]|\d+\.)")


def _md(text: str) -> str:
    return _MD_LINE_START.sub(r"\1\\\2", _MD_INLINE.sub(r"\\\1", text))


def _anchor(index: int, word: str) -> str:
    """GitHub / Obsidian 风格锚点, 与标题 "## 1. word" 生成的 id 对得上。"""
    return f"{index}-" + re.sub(r"[^\w\- ]", "", word.casefold()).replace(" ", "-")


def render_markdown(rows) -> str:
    out = ["# 📖 我的词库", "",
           f"> 共 **{len(rows)}** 个词条 · 导出于 {_now()} · 按收藏时间排序（最新在前）", ""]
    if rows:
        out += [" · ".join(f"[{_md(word)}](#{_anchor(i, word)})"
                           for i, (word, *_rest) in enumerate(rows, 1)), ""]
    for index, (word, meaning, example, translation, created_at) in enumerate(rows, 1):
        out += ["---", "", f"## {index}. {_md(word)}", ""]
        groups = _meaning_groups(meaning) or [["(无释义)"]]
        for number, group in enumerate(groups):
            if number:
                out.append("")          # 空行断开列表: 两组释义渲染成两个列表, 不画分隔符号
            out += [f"- {_md(line)}" for line in group]
        if example:
            out += ["", f"> *{_md(example)}*"]
            if translation:
                out += [">", f"> {_md(translation)}"]
        if created_at:
            out += ["", f"<sub>收藏于 {_date(created_at)}</sub>"]
        out.append("")
    return "\n".join(out)


_HTML_STYLE = """
:root{--ink:#1f2937;--muted:#6b7280;--accent:#4f6bed;--bg:#f4f6fd}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 "Segoe UI","Microsoft YaHei",sans-serif}
header{max-width:1000px;margin:auto;padding:32px 24px 8px}
h1{margin:0;font-size:28px}
.meta{color:var(--muted);font-size:14px}
main{max-width:1000px;margin:auto;padding:8px 24px 40px;display:grid;
     grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px}
.card{position:relative;overflow:hidden;background:#fff;border-radius:12px;padding:18px 18px 14px;
      box-shadow:0 1px 3px rgba(31,41,55,.08);break-inside:avoid;display:flex;flex-direction:column}
.card::before{content:"";position:absolute;left:0;right:0;top:0;height:4px;background:var(--accent)}
.word{font-size:22px;color:#1e3a8a;margin:0 0 6px}
.no{display:inline-block;min-width:2.2em;color:var(--muted);font-size:13px;font-weight:400;
    font-variant-numeric:tabular-nums}
.meaning{margin:0;padding-left:18px;word-break:keep-all;overflow-wrap:anywhere}
.meaning+.meaning{margin-top:8px;padding-top:8px;border-top:1px dashed #d0d4e4}
.example{margin-top:10px;padding:8px 10px;background:var(--bg);border-radius:8px}
.en{font-style:italic}
.zh{color:var(--muted);font-size:14px}
.date{color:var(--muted);font-size:12px;margin-top:auto;padding-top:8px;text-align:right}
@media print{body{background:#fff}.card{box-shadow:none;border:1px solid #ddd}}
"""


def render_html(rows) -> str:
    """单文件网页: 内联 CSS, 不引外部资源、不含脚本, 离线打开和打印成 PDF 都不依赖网络。

    所有文本经 html.escape: 释义来自第三方接口, 不能让它往页面里注入标签或脚本。
    """
    e = html_escape
    cards = []
    for index, (word, meaning, example, translation, created_at) in enumerate(rows, 1):
        groups = _meaning_groups(meaning) or [["(无释义)"]]
        lists = "".join('<ul class="meaning">' + "".join(f"<li>{e(line)}</li>" for line in group) + "</ul>"
                        for group in groups)
        card = [f'<article class="card"><h2 class="word"><span class="no">{index}</span>{e(word)}</h2>',
                lists]
        if example:
            zh = f'<div class="zh">{e(translation)}</div>' if translation else ""
            card.append(f'<div class="example"><div class="en">{e(example)}</div>{zh}</div>')
        if created_at:
            card.append(f'<div class="date">收藏于 {e(_date(created_at))}</div>')
        card.append("</article>")
        cards.append("".join(card))
    return ("<!DOCTYPE html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>我的词库 · {len(rows)} 个词条</title><style>{_HTML_STYLE}</style></head>\n<body>"
            f"<header><h1>📖 我的词库</h1><p class=\"meta\">共 {len(rows)} 个词条 · 导出于 "
            f"{e(_now())} · 按收藏时间排序（最新在前）</p></header>\n<main>\n"
            + "\n".join(cards) + "\n</main></body></html>\n")


def render_text(rows) -> str:
    """便于打印 / 背诵: 每个词一段, 释义保留原有换行。"""
    blocks = [f"我的词库 · 共 {len(rows)} 个词条 · 导出于 {_now()}"]
    for word, meaning, example, translation, _ in rows:
        lines = [word, meaning]
        if example:
            lines.append(f"例: {example}")
            if translation:
                lines.append(f"    {translation}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


# ── 写文件 ────────────────────────────────────────────────────

_TEXT_RENDERERS = {"markdown": render_markdown, "html": render_html, "anki": render_anki}


def render(fmt: str, entries) -> bytes:
    if fmt == "json":
        return render_json(entries).encode("utf-8")       # RFC 8259: JSON 不带 BOM
    rows = export_rows(entries)
    if fmt == "xlsx":
        return render_xlsx(rows)
    if fmt == "csv":
        # utf-8-sig: 带 BOM, 否则 Excel 按 GBK 打开 CSV, 中文释义全是乱码(mojibake)
        return render_csv(rows).encode("utf-8-sig")
    if fmt == "text":
        return render_text(rows).encode("utf-8-sig")      # 旧版记事本靠 BOM 认 UTF-8
    # Markdown / HTML / Anki 的读者都默认 UTF-8, BOM 反而会混进第一行
    return _TEXT_RENDERERS[fmt](rows).encode("utf-8")


def _atomic_write(path: Path, data: bytes) -> None:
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


def export_vocabulary(store, path) -> int:
    """按 path 的后缀选格式, 导出全部词条, 返回条数。

    不认识的后缀抛 ValueError, 不写文件(以前会静默写成 CSV, 用户打开才发现格式不对)。
    原子写: 中途失败(磁盘满 / 文件被 Excel 占用)不会留下半个文件, 也不会冲掉上一次导出。
    """
    path = Path(path)
    fmt = format_for(path)
    entries = store.search()
    _atomic_write(path, render(fmt, entries))
    return len(entries)
