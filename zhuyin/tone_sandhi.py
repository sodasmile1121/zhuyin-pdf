"""Tone sandhi for "一" and "不". Handled uniformly by rules, replacing pypinyin's approach of only changing tones for words in its dictionary.

Reading format follows pypinyin: the neutral tone is written after the symbols (ㄅㄨ˙, ㄧ˙).
The tone of the following character is always its base tone (for a neutral-tone character, its first non-neutral reading).
"""
import json
import os
from typing import List, Optional
from pypinyin import pinyin, Style

# "一" keeps its base tone ㄧ
YI_KEEP_AFTER = ("第", "統", "唯", "萬", "十", "之", "專", "單", "劃", "星期", "週", "周", "禮拜")  # word endings / ordinals / weekdays
YI_KEEP_BEFORE_WORDS = ("一月", "一號", "一樓", "一年級")                                         # ordinals / dates
DIGITS = set("零〇二三四五六七八九")                                                           # digits read one by one
# Measure words excluded from "看一看"-style reduplicated verbs (the 一 in 一個一個, 一天一天 still changes tone by the normal rule)
MEASURE_WORDS = set("個天年次件條本張隻位片塊顆杯份句步口頁面場回遍趟點些群堆批對雙盞根枝支朵棵株座棟艘輛架部冊篇首幅匹瓶碗盤桶盒箱層級項則粒滴")

_base_tone_cache = {}


def _taiwan_char_readings() -> dict:
    """Single characters the Taiwan readings table always reads differently from pypinyin (寂 ㄐㄧˊ, 夕 ㄒㄧˋ ...): their base tone is the Taiwan one,
    so 不寂寞 gives ㄅㄨˋ (寂 is tone 2 in Taiwan, tone 4 on the mainland)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "taiwan_readings.json")
    with open(path, encoding="utf-8") as f:
        rules = json.load(f).get("word_rules", [])
    return {r["word"]: r["zy"] for r in rules if len(r["word"]) == 1 and not r.get("only_when")}


_TAIWAN_CHAR = _taiwan_char_readings()


def _tone_of(zy: str) -> int:
    if zy.endswith("˙") or zy.startswith("˙"):
        return 5
    return {"ˊ": 2, "ˇ": 3, "ˋ": 4}.get(zy[-1], 1)


def base_tone(ch: str) -> Optional[int]:
    """Base tone (1-4) of a single character; None if unavailable."""
    if ch in _base_tone_cache:
        return _base_tone_cache[ch]
    t = None
    if ch == "一":
        t = 1
    elif ch == "不":
        t = 4
    elif ch in _TAIWAN_CHAR:
        t = _tone_of(_TAIWAN_CHAR[ch])
    else:
        for zy in (pinyin(ch, style=Style.BOPOMOFO, heteronym=True, errors="ignore") or [[]])[0]:
            if _tone_of(zy) != 5:
                t = _tone_of(zy)
                break
    _base_tone_cache[ch] = t
    return t


def _is_cjk(c: str) -> bool:
    return 0x4E00 <= ord(c) <= 0x9FFF


def apply_yi_bu(page: str, chars_zy: List[str]) -> None:
    """Mark every "一" and "不" in page with its rule-based tone, in place. chars_zy has the same length as page."""
    n = len(page)
    for i, c in enumerate(page):
        if c not in "一不" or not chars_zy[i]:
            continue
        prev = page[i - 1] if i > 0 else ""
        nxt = page[i + 1] if i + 1 < n else ""
        nxt_tone = base_tone(nxt) if nxt and _is_cjk(nxt) else None
        if c == "一" and page[i + 1:i + 3] == "會兒":
            nxt_tone = 3                                               # 一會兒: here 會 is ㄏㄨㄟˇ (fixed reading), so 一 becomes ㄧˋ

        if c == "不":
            if prev == "差" and nxt == "多":                          # 差不多
                chars_zy[i] = "ㄅㄨ˙"
            elif nxt_tone == 4:
                chars_zy[i] = "ㄅㄨˊ"
            else:
                chars_zy[i] = "ㄅㄨˋ"
            continue

        # ---- 一 ----
        tail = any(page[max(0, i - len(p)):i] == p for p in YI_KEEP_AFTER)
        ordinal = any(page[i:i + len(w)] == w for w in YI_KEEP_BEFORE_WORDS)
        digits = nxt in DIGITS or prev in DIGITS
        if tail or ordinal or digits or not nxt or not _is_cjk(nxt):
            chars_zy[i] = "ㄧ"                                          # base tone (word ending, ordinal, digit by digit, standalone)
        elif prev and prev == nxt and _is_cjk(prev) and prev not in MEASURE_WORDS:
            chars_zy[i] = "ㄧ˙"                                         # 看一看、想一想
        elif nxt_tone == 4:
            chars_zy[i] = "ㄧˊ"
        elif nxt_tone in (1, 2, 3):
            chars_zy[i] = "ㄧˋ"
        else:
            chars_zy[i] = "ㄧ"
