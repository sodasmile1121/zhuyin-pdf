import json
import os
import unicodedata
from typing import List, Tuple, Dict
from opencc import OpenCC
from pypinyin import pinyin, Style
from zhuyin.de_rules import apply_de_complement, apply_de_particle
from zhuyin.measure_words import apply_measure_ge
from zhuyin.shu_verb import apply_shu_verb
from zhuyin.bei_carry import apply_bei_carry
from zhuyin.kin_terms import apply_kin_terms
from zhuyin.context_rules import (apply_chang, apply_dao_fall, apply_huan, apply_jiao_teach, apply_jue_sleep, apply_le_liao,
                                   apply_tiao_adjust, apply_zhong_verb, fix_zhong_noun)
from zhuyin.tone_sandhi import apply_yi_bu

# Character-by-character traditional->simplified conversion (t2s, no word-level conversion), then hand to pypinyin: its simplified dictionary is more complete than the traditional one.
# Length and positions are unchanged, so each reading maps back to the original traditional character.
_t2s = OpenCC("t2s")

# "著" is first converted to "着" before lookup (zhe / zháo / zhuó etc.).
# Only in the words below does "著" read ㄓㄨˋ, so it stays unchanged.
ZHU_WORDS = ["著作", "著名", "顯著", "名著", "原著", "巨著", "土著", "著稱", "卓著", "昭著",
             "編著", "專著"]

_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
_TW_PATH = os.path.join(_DATA_DIR, "taiwan_readings.json")
with open(_TW_PATH, encoding="utf-8") as _f:
    TAIWAN_RULES = json.load(_f)


# Fixed-readings word table (words pypinyin gets wrong; the reading is specified directly)
with open(os.path.join(_DATA_DIR, "fixed_readings.json"), encoding="utf-8") as _f:
    FIXED_WORDS = json.load(_f)["words"]


def _word_spans(text: str, words: List[str]) -> List[Tuple[int, int, int]]:
    """Return (start, end, index of the word in words); end is exclusive."""
    spans = []
    for wi, w in enumerate(words):
        start = text.find(w)
        while start != -1:
            spans.append((start, start + len(w), wi))
            start = text.find(w, start + 1)
    return spans


def prepare_for_pinyin(page: str) -> str:
    """"著" rule + traditional->simplified. The output length always equals the input length."""
    chars = list(page)
    protected = set()
    for s, e, _ in _word_spans(page, ZHU_WORDS):
        protected.update(i for i in range(s, e) if page[i] == "著")
    for i, c in enumerate(chars):
        if c == "著" and i not in protected:
            chars[i] = "着"
    simplified = _t2s.convert("".join(chars))
    if len(simplified) != len(page):
        raise ValueError("character count changed after t2s; cannot align one-to-one")
    # a rare simplified form outside the basic plane (藷 -> 𫉄, 蟳 -> 𫊻) has no reading in pypinyin: keep the original
    # (2026-12-29: a dropped reading shifted every later one and the conversion crashed)
    return "".join(o if ord(c) > 0xFFFF else c for o, c in zip(chars, simplified))


def apply_fixed_readings(page: str, chars_zy: List[str]) -> None:
    """Override readings from the fixed-readings table. zy corresponds to the word character by character; None means leave that character alone."""
    for rule in FIXED_WORDS:
        for start, _, _ in _word_spans(page, [rule["word"]]):
            for k, zy in enumerate(rule["zy"]):
                if zy is not None and chars_zy[start + k]:
                    chars_zy[start + k] = zy


def apply_taiwan_readings(page: str, chars_zy: List[str]) -> None:
    """chars_zy has the same length as page ('' for non-Chinese characters); applies the Taiwan readings table in place.
    First the characters with one reading only (a neutral tone already there stays), then the word rules."""
    single = TAIWAN_RULES.get("single_chars", {})
    for i, c in enumerate(page):
        zy = single.get(c)
        if zy and chars_zy[i] and "˙" not in chars_zy[i]:
            chars_zy[i] = zy
    for rule in TAIWAN_RULES.get("word_rules", []):
        only_when = rule.get("only_when")
        for s, _, _ in _word_spans(page, [rule["word"]]):
            if only_when is None or chars_zy[s + rule["index"]] in only_when:
                chars_zy[s + rule["index"]] = rule["zy"]


def get_pinyin(text: List[str]) -> List[List[Dict[str, str]]]:
    total_res = []
    for page in text:
        prepared = prepare_for_pinyin(page)
        zy = pinyin(prepared, style=Style.BOPOMOFO, errors='ignore')
        if len(zy) != sum(1 for c in page if 0x4E00 <= ord(c) <= 0x9FFF):
            # a character pypinyin can't read would shift every later reading: read them one by one instead
            zy = [(pinyin(p, style=Style.BOPOMOFO, errors='ignore') or [[""]])[0] for c, p in zip(page, prepared)
                  if 0x4E00 <= ord(c) <= 0x9FFF]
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
        apply_huan(page, page_zy)
        apply_chang(page, page_zy)
        apply_le_liao(page, page_zy)
        apply_zhong_verb(page, page_zy)
        fix_zhong_noun(page, page_zy)
        apply_tiao_adjust(page, page_zy)
        apply_dao_fall(page, page_zy)
        apply_jue_sleep(page, page_zy)
        apply_jiao_teach(page, page_zy)
        apply_measure_ge(page, page_zy)
        apply_shu_verb(page, page_zy)
        apply_bei_carry(page, page_zy)
        apply_kin_terms(page, page_zy)
        apply_yi_bu(page, page_zy)   # Last: needs the final reading of the next character
        total_res.append([{"char": c, "zy": z} for c, z in zip(page, page_zy)])
    return total_res
