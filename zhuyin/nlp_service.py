import json
import os
import unicodedata
from typing import List, Tuple, Dict
from opencc import OpenCC
from pypinyin import pinyin, Style
from zhuyin.de_rules import apply_de_complement, apply_de_particle
from zhuyin.tone_sandhi import apply_yi_bu

# 繁→簡「逐字」轉換（t2s 不做詞彙轉換），再交給 pypinyin：簡體詞庫比繁體完整。
# 轉完字數與位置不變，讀音可一一對回原本的繁體字。
_t2s = OpenCC("t2s")

# 「著」預設先轉成「着」再查讀音（zhe / zháo / zhuó 等）。
# 只有下列詞裡的「著」讀 ㄓㄨˋ，維持原字。
ZHU_WORDS = ["著作", "著名", "顯著", "名著", "原著", "巨著", "土著", "著稱", "卓著", "昭著",
             "編著", "專著"]

_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
_TW_PATH = os.path.join(_DATA_DIR, "taiwan_readings.json")
with open(_TW_PATH, encoding="utf-8") as _f:
    TAIWAN_RULES = json.load(_f)


# 固定讀音詞表（pypinyin 給錯的詞，直接指定讀音）
with open(os.path.join(_DATA_DIR, "fixed_readings.json"), encoding="utf-8") as _f:
    FIXED_WORDS = json.load(_f)["words"]


def _word_spans(text: str, words: List[str]) -> List[Tuple[int, int, int]]:
    """回傳 (起, 迄, 詞在 words 的索引)；迄為不含。"""
    spans = []
    for wi, w in enumerate(words):
        start = text.find(w)
        while start != -1:
            spans.append((start, start + len(w), wi))
            start = text.find(w, start + 1)
    return spans


def prepare_for_pinyin(page: str) -> str:
    """著 規則 + 繁轉簡。輸出長度必與輸入相同。"""
    chars = list(page)
    protected = set()
    for s, e, _ in _word_spans(page, ZHU_WORDS):
        protected.update(i for i in range(s, e) if page[i] == "著")
    for i, c in enumerate(chars):
        if c == "著" and i not in protected:
            chars[i] = "着"
    simplified = _t2s.convert("".join(chars))
    if len(simplified) != len(page):
        raise ValueError("繁轉簡後字數改變，無法一一對位")
    return simplified


def apply_fixed_readings(page: str, chars_zy: List[str]) -> None:
    """依固定讀音詞表覆蓋讀音。zy 與詞逐字對應，None 表示該字不動。"""
    for rule in FIXED_WORDS:
        for start, _, _ in _word_spans(page, [rule["word"]]):
            for k, zy in enumerate(rule["zy"]):
                if zy is not None and chars_zy[start + k]:
                    chars_zy[start + k] = zy


def apply_taiwan_readings(page: str, chars_zy: List[str]) -> None:
    """chars_zy 與 page 等長（非漢字為 ''）；就地套用臺灣讀音修正表。"""
    for rule in TAIWAN_RULES.get("word_rules", []):
        for s, _, _ in _word_spans(page, [rule["word"]]):
            chars_zy[s + rule["index"]] = rule["zy"]


def get_pinyin(text: List[str]) -> List[List[Dict[str, str]]]:
    total_res = []
    for page in text:
        zy = pinyin(prepare_for_pinyin(page), style=Style.BOPOMOFO, errors='ignore')
        char_idx, zy_idx = 0, 0
        page_zy = []
        while char_idx < len(page):
            char = page[char_idx]
            if 0x4E00 <= ord(char) <= 0x9FFF:
                page_zy.append(zy[zy_idx][0])
                zy_idx += 1
            else:
                page_zy.append("")
            char_idx += 1
        apply_taiwan_readings(page, page_zy)
        apply_fixed_readings(page, page_zy)
        apply_de_particle(page, page_zy)
        apply_de_complement(page, page_zy)
        apply_yi_bu(page, page_zy)   # 最後做：需要後一字的最終讀音
        total_res.append([{"char": c, "zy": z} for c, z in zip(page, page_zy)])
    return total_res
