"""英语词库的词头规范化与旧数据只读展示,不修改旧数据库记录。"""
import re

_ENGLISH_WORD = re.compile(r"[A-Za-z]+(?:['-][A-Za-z]+)*")
_EDGE_PUNCTUATION = " \t\r\n\"'“”‘’.,!?;:，。！？；：()（）[]【】"


def english_word(text: str) -> str:
    """去掉选区边缘标点,内部只允许单词撇号/连字符,句子和中文不作为词头。"""
    word = (text or "").strip(_EDGE_PUNCTUATION).replace("’", "'").replace("‘", "'")
    return word if len(word) <= 60 and _ENGLISH_WORD.fullmatch(word) else ""


def speakable_word(source: str, translation: str = "") -> str:
    """Alt+Enter 朗读用: 返回要念的英文单词, 没有就返回空串(调用方据此不发声)。

    规则只有两条, 都只认"单个英文单词", 中文和句子一律不念:
    1. 原文本身是英文单词 → 念原文(英译中的常见情况)。
    2. 原文不是(例如中文"时间") → 取译文第一个义项, 它是英文单词才念(中译英)。
    第 2 条只用于译文: 原文 "hello, world" 是短语, 不能被截成 hello 念出来。
    """
    word = english_word(source)
    if word:
        return word
    first = re.split(r"[;；,，\n]", (translation or "").strip(), maxsplit=1)[0]
    return english_word(first)


def display_entry(entry: dict) -> dict:
    """英文条目显示中文释义;旧中文条目从已有译词取词头,不猜造/联网翻译。"""
    word = english_word(entry["word"])
    if word:
        return {**entry, "display_word": word, "chinese_meaning": entry["meaning"],
                "legacy": False}
    first = re.split(r"[;；\n]", entry["meaning"].strip(), maxsplit=1)[0].strip()
    # 只接受明确的第一个英文译词,不从英文句子随意取首词。
    word = english_word(first)
    return {**entry, "display_word": word, "chinese_meaning": entry["word"],
            "legacy": True}
