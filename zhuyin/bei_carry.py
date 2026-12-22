"""The verb "背" meaning to carry on one's back (背書包, 背著行李) is read ㄅㄟ; other uses stay ㄅㄟˋ (背後, 背景, 背誦, 背叛, 背著手).

pypinyin reads the carrying sense as ㄅㄟˋ (小熊背著書包), so this rule corrects it.
Conservative (better to miss than to misjudge): only a "背" that pypinyin read as ㄅㄟˋ, and only when it is followed (directly or after 著 / 起)
by an item that is typically carried on the back. People are not included on purpose: 背著媽媽走 (carry) and 背著媽媽偷偷出門 (behind her back) look alike.
Reading format follows pypinyin (ㄅㄟ).
"""
from typing import List

CARRIED_ITEMS = ("書包", "背包", "包包", "行李", "書袋", "水壺", "籃子", "竹簍")


def apply_bei_carry(page: str, chars_zy: List[str]) -> None:
    for i, c in enumerate(page):
        if c != "背" or chars_zy[i] != "ㄅㄟˋ":
            continue
        rest = page[i + 1:]
        if rest[:1] in ("著", "起"):
            rest = rest[1:]
        if rest.startswith(CARRIED_ITEMS):
            chars_zy[i] = "ㄅㄟ"
