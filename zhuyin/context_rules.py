"""Small context rules for 還, 長 and 了 (conservative: better to miss than to misjudge).

Reading format follows pypinyin (ㄏㄨㄢˊ, ㄔㄤˊ, ㄌㄧㄠˇ).
"""
from typing import List

from zhuyin.de_rules import DE_ADJ_CHARS, DE_VERB_CHARS

CLAUSE_END = set("，。、；：？！」』）…—\n ")


def _at_clause_end(page: str, j: int) -> bool:
    return j >= len(page) or page[j] in CLAUSE_END


def apply_huan(page: str, chars_zy: List[str]) -> None:
    """還 meaning "to return" is ㄏㄨㄢˊ. As an adverb (還是, 還有, 他還在) it is ㄏㄞˊ and always has a predicate after it, so a 還 that
    ends a clause (記得還, 要還) or is followed by the particle 了 and then the end of the clause (借的書還了) can only be the verb.
    Followed by 給 書 錢 債 原 ... pypinyin already gets it right."""
    for i, c in enumerate(page):
        if c != "還" or chars_zy[i] != "ㄏㄞˊ":
            continue
        if _at_clause_end(page, i + 1) or (page[i + 1] == "了" and _at_clause_end(page, i + 2)):
            chars_zy[i] = "ㄏㄨㄢˊ"


# after these a "長" is the adjective "long"; excluded when 長 is followed by a growth word (好好長大, 很長大 is not meant)
BEFORE_LONG = set("很好太真最更特")
GROWTH_NEXT = set("大高出成胖壯得起滿進")


def apply_chang(page: str, chars_zy: List[str]) -> None:
    """長 meaning "long" is ㄔㄤˊ: 很長, 好長, 太長, 太長了, 又長又寬. pypinyin reads these ㄓㄤˇ.
    Growth and rank stay ㄓㄤˇ (長大, 長高, 長出來, 又長了一歲, 校長, 班長)."""
    for i, c in enumerate(page):
        if c != "長" or chars_zy[i] != "ㄓㄤˇ" or i == 0:
            continue
        prev, nxt = page[i - 1], page[i + 1] if i + 1 < len(page) else ""
        if prev in BEFORE_LONG and nxt not in GROWTH_NEXT:
            chars_zy[i] = "ㄔㄤˊ"
        elif prev == "又" and nxt == "又":
            chars_zy[i] = "ㄔㄤˊ"


def apply_le_liao(page: str, chars_zy: List[str]) -> None:
    """了 in a potential complement "V不了" (吃不了, 走不了) is ㄌㄧㄠˇ. ("V得了" is handled together with 得 in de_rules.)"""
    for i, c in enumerate(page):
        if c == "了" and i >= 2 and page[i - 1] == "不" and chars_zy[i] == "ㄌㄜ˙" \
                and (page[i - 2] in DE_VERB_CHARS or page[i - 2] in DE_ADJ_CHARS):
            chars_zy[i] = "ㄌㄧㄠˇ"
