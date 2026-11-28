"""单词例句查询: 有道词典 jsonapi (免费, 无需 key).

只服务"词库词条详情"这一处, 与 translator/word_dict.py 的分工:
- word_dict 在**翻译时**补词性/多词义, 属于翻译链路, 失败要静默回退;
- 这里是**看词库时**按需补一条例句, 属于学习辅助, 失败就显示"未找到例句",
  绝不影响翻译、收藏与朗读。

接口返回里例句至少有三种来源, 优先级按"英文原句 + 中文翻译"的完整度排:
blng_sents_part (双语例句) > auth_sents_part (权威英文例句, 无译文)。
"""
import re

import requests

_API = "https://dict.youdao.com/jsonapi"
_TIMEOUT = 5
_MAX_LEN = 160  # 例句上限: 太长念不完, 详情页也放不下

# 打分用的区间: 4~16 词最像"一条能背下来、也能念完的例句"。下限定在 4 而不是 6,
# 是因为 "Time flies." 这种短句本来就是好例句; 真正要压的是 24 词以上的从句堆叠。
_IDEAL_MIN, _IDEAL_MAX = 4, 16
_TOO_LONG = 24

_BOLD = re.compile(r"</?b>")
_CJK = re.compile(r"[\u4e00-\u9fff]")
_SPACES = re.compile(r"\s+")


def _clean(text) -> str:
    return _SPACES.sub(" ", _BOLD.sub("", str(text or ""))).strip()


def _score(sentence: str) -> int:
    """给候选例句打分。接口返回的顺序是按相关度排的, 不是按"适合学习"排的 ——
    实测同一个词的前三条里, 常常第一条是 25 词以上的长句, 或者干脆被截断在半句。

    加分项: 长度落在 6~16 词(+2)、以句末标点收尾(+2, 说明没被截断)。
    减分项: 超过 24 词(-2)、带引号(-1, 台词/引用脱离语境难理解)。
    全都不合格时仍然返回分数最低的那条 —— 空手而归比例句不完美更糟。
    """
    words = len(sentence.split())
    score = 0
    if _IDEAL_MIN <= words <= _IDEAL_MAX:
        score += 2
    elif words > _TOO_LONG:
        score -= 2
    if sentence[-1:] in (".", "!", "?"):
        score += 2
    if any(quote in sentence for quote in ('"', "“", "”")):
        score -= 1
    return score


def _best(candidates, word: str):
    """按分数挑一条, 同分保留接口原顺序(用 -index 让 max 取靠前的)。"""
    scored = [(_score(sentence), index, sentence, translation)
              for index, (sentence, translation) in enumerate(candidates)
              if _usable(sentence, word)]
    if not scored:
        return None
    _, _, sentence, translation = max(scored, key=lambda item: (item[0], -item[1]))
    return {"sentence": sentence, "translation": translation}


def _usable(sentence: str, word: str) -> bool:
    """是不是一条能用的例句: 英文原句、含该词、长度适中、不是半截短语。"""
    if not sentence or len(sentence) > _MAX_LEN:
        return False
    if _CJK.search(sentence) or len(sentence.split()) < 2:
        return False
    return re.search(rf"\b{re.escape(word)}\b", sentence, re.IGNORECASE) is not None


def parse_example(payload: dict, word: str):
    """从 jsonapi 响应里挑一条例句, 返回 {"sentence", "translation"}; 挑不到返回 None。

    数据结构是接口私有的, 这里把"取哪一段"集中在此函数, 接口改版时只需要改这一处。
    """
    word = _clean(word)
    if not word or not isinstance(payload, dict):
        return None

    pairs = payload.get("blng_sents_part") or {}
    pairs = pairs.get("sentence-pair") if isinstance(pairs, dict) else None
    picked = _best([(_clean(pair.get("sentence")), _clean(pair.get("sentence-translation")))
                    for pair in (pairs if isinstance(pairs, list) else [])
                    if isinstance(pair, dict)], word)
    if picked:
        return picked

    auth = payload.get("auth_sents_part") or {}
    return _best([(_clean(item.get("foreign")), "")
                  for item in ((auth.get("sent") or []) if isinstance(auth, dict) else [])
                  if isinstance(item, dict)], word)


def lookup_example(word: str):
    """联网取一条例句; 任何异常都返回 None, 由界面显示"未找到例句"。"""
    word = _clean(word)
    # 只对英文单词取例句: 中文词没有英文例句可言, 旧词库里的中文词头直接跳过。
    if not word or _CJK.search(word):
        return None
    try:
        response = requests.get(_API, params={"q": word}, timeout=_TIMEOUT,
                                headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        return parse_example(response.json(), word)
    except Exception:
        return None
