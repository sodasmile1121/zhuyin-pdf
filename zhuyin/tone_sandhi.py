"""「一」「不」變調。以規則一律處理，取代 pypinyin 只對詞庫內詞語變調的做法。

讀音格式沿用 pypinyin：輕聲寫在後面（ㄅㄨ˙、ㄧ˙）。
「後面那個字是幾聲」一律用它的本調（輕聲字取其第一個非輕聲讀音）。
"""
from typing import List, Optional
from pypinyin import pinyin, Style

# 「一」維持本調 ㄧ
YI_KEEP_AFTER = ("第", "統", "唯", "萬", "十", "之", "專", "單", "劃", "星期", "週", "周", "禮拜")  # 詞尾／序數／星期
YI_KEEP_BEFORE_WORDS = ("一月", "一號", "一樓", "一年級")                                         # 序數／日期
DIGITS = set("零〇二三四五六七八九")                                                           # 逐字唸的數字
# 「看一看」類重疊動詞要排除的量詞（一個一個、一天一天 的「一」仍依規則變調）
MEASURE_WORDS = set("個天年次件條本張隻位片塊顆杯份句步口頁面場回遍趟點些群堆批對雙")

_base_tone_cache = {}


def _tone_of(zy: str) -> int:
    if zy.endswith("˙") or zy.startswith("˙"):
        return 5
    return {"ˊ": 2, "ˇ": 3, "ˋ": 4}.get(zy[-1], 1)


def base_tone(ch: str) -> Optional[int]:
    """單字的本調（1~4）；取不到回傳 None。"""
    if ch in _base_tone_cache:
        return _base_tone_cache[ch]
    t = None
    if ch == "一":
        t = 1
    elif ch == "不":
        t = 4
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
    """就地把 page 中每個「一」「不」標成規則變調。chars_zy 與 page 等長。"""
    n = len(page)
    for i, c in enumerate(page):
        if c not in "一不" or not chars_zy[i]:
            continue
        prev = page[i - 1] if i > 0 else ""
        nxt = page[i + 1] if i + 1 < n else ""
        nxt_tone = base_tone(nxt) if nxt and _is_cjk(nxt) else None

        if c == "不":
            if prev == "差" and nxt == "多":                          # 差不多
                chars_zy[i] = "ㄅㄨ˙"
            elif prev and nxt and _is_cjk(prev) and prev == nxt:      # A不A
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
            chars_zy[i] = "ㄧ"                                          # 本調（詞尾、序數、逐字數字、單獨）
        elif prev and prev == nxt and _is_cjk(prev) and prev not in MEASURE_WORDS:
            chars_zy[i] = "ㄧ˙"                                         # 看一看、想一想
        elif nxt_tone == 4:
            chars_zy[i] = "ㄧˊ"
        elif nxt_tone in (1, 2, 3):
            chars_zy[i] = "ㄧˋ"
        else:
            chars_zy[i] = "ㄧ"
