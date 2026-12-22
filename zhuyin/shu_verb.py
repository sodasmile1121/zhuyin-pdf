"""The verb "數" (to count) is read ㄕㄨˇ; the noun "數" (a number) is read ㄕㄨˋ.

pypinyin reads most verb uses as ㄕㄨˋ (他數了這個數, 數一數, 我會數到一百), so this rule corrects them.
Conservative (better to miss than to misjudge): only "數" that pypinyin read as ㄕㄨˋ, and only when the next characters
are a clear verb marker:
  - 了 到 錢 也 遍 起 過                    (數了, 數到十, 數錢, 數也數不清, 數遍, 數起來, 數過)
  - 一數 / 一下                            (數一數, 數一下; the second 數 of 數一數 and 數了數 is a verb too)
  - 不清 / 不完 / 不盡                      (數不清)
  - 日子 星星 羊 鈔票 硬幣 銅板 糖果 珠子 石頭    (數日子, 數星星)
Skipped when the character before is the end of a compound noun (人數, 次數, 多數, 總數 ...), and never touched:
數學, 數量, 數字, 數據, 數目, 數十, 這個數.
Reading format follows pypinyin (ㄕㄨˇ).
"""
from typing import List

VERB_MARKERS = set("了到錢也遍起過")
VERB_NEGATIVE = ("不清", "不完", "不盡")
# typical things that are counted (數日子, 數星星, 數羊, 數鈔票); 數日 / 數天 / 數百 mean "several" and are not in this list
COUNTED_OBJECTS = ("日子", "星星", "羊", "鈔票", "硬幣", "銅板", "糖果", "珠子", "石頭")
# the character before 數 ends a compound noun: 人數 次數 點數 分數 件數 字數 位數 總數 層數 級數 項數 筆數 張數 條數 個數 倍數 多數 少數
NOUN_ENDINGS = set("人次點分件字位總層級項筆張條個倍多少")


def apply_shu_verb(page: str, chars_zy: List[str]) -> None:
    for i, c in enumerate(page):
        if c != "數" or chars_zy[i] != "ㄕㄨˋ":
            continue
        if i > 0 and page[i - 1] in NOUN_ENDINGS:
            continue
        nxt = page[i + 1] if i + 1 < len(page) else ""
        verb = nxt in VERB_MARKERS or page[i + 1:i + 3] in VERB_NEGATIVE or page[i + 1:].startswith(COUNTED_OBJECTS)
        if nxt == "一" and page[i + 2:i + 3] in ("數", "下"):
            verb = True
            if page[i + 2:i + 3] == "數" and chars_zy[i + 2] == "ㄕㄨˋ":
                chars_zy[i + 2] = "ㄕㄨˇ"
        if i >= 2 and page[i - 1] in "了一" and page[i - 2] == "數":     # 數了數: the second 數 is a verb too
            verb = True
        if verb:
            chars_zy[i] = "ㄕㄨˇ"
