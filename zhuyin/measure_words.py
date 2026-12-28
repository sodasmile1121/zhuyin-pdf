"""Neutral tone for the measure word "個".

In Taiwan, "個" used as a measure word is read ㄍㄜ˙ (一個人, 兩個蘋果, 每個孩子). Other uses keep ㄍㄜˋ (個別, 個性, 各個, 高個子).
Other measure words (張, 本, 位, 隻 ...) keep their own tones, so this is deliberately limited to "個".

Conservative rule (better to miss than to misjudge): only when the character before "個" is a numeral or a determiner.
Cases such as 是個好學生 or 有個人 are not handled, because the preceding word alone doesn't prove it is a measure word.
Reading format follows pypinyin: the neutral tone is written after the symbols (ㄍㄜ˙).
"""
from typing import List

# numerals, "幾", "半", "每", "整" (整個), and the determiners 這 / 那 / 哪
BEFORE_MEASURE_GE = set("零〇一二兩三四五六七八九十百千萬幾半每整這那哪")


SPACES = " \u3000\t"
BLANK_MARKS = set("_＿")


def _after_number(page: str, i: int) -> bool:
    """Is the character before position i (spaces skipped) a numeral, or a blank where a number is written
    (「有（　　）個」, 「＿＿個」)? Worksheets put a space between a digit and its measure word (「3 個」)."""
    j = i - 1
    while j >= 0 and page[j] in SPACES:
        j -= 1
    if j < 0:
        return False
    prev = page[j]
    if prev in BEFORE_MEASURE_GE or prev.isdigit() or prev in BLANK_MARKS:
        return True
    if prev in ")）":                                   # a pair of brackets with nothing but spaces between: a blank
        k = j - 1
        while k >= 0 and j - k <= 12 and page[k] in SPACES:
            k -= 1
        return k >= 0 and page[k] in "(（"
    return False


def apply_measure_ge(page: str, chars_zy: List[str]) -> None:
    for i, c in enumerate(page):
        if c != "個" or i == 0 or not chars_zy[i].startswith("ㄍㄜ"):
            continue
        if _after_number(page, i):
            chars_zy[i] = "ㄍㄜ˙"
