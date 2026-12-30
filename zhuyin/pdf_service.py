import os
import re
import unicodedata
import fitz
from typing import List


def _stacked(raw: dict) -> bool:
    """Characters piled up on one spot with no width (three or more in a row): what a PDF exported from Word gives when
    MuPDF takes the text of an /ActualText tag for a run of glyphs drawn one by one."""
    for b in raw["blocks"]:
        for l in b.get("lines", []):
            cs = [c for s in l["spans"] for c in s["chars"] if not c["c"].isspace()]
            run = 0
            for a, c in zip(cs, cs[1:]):
                if c["bbox"][2] - c["bbox"][0] < 0.01 and abs(c["origin"][0] - a["origin"][0]) < 0.01:
                    run += 1
                    if run >= 2:
                        return True
                else:
                    run = 0
    return False


def _odd(raw: dict) -> int:
    """Characters that can't be read: private-use codes and the replacement character."""
    return sum(1 for b in raw["blocks"] for l in b.get("lines", []) for s in l["spans"] for c in s["chars"]
               if c["c"] == "\ufffd" or "\ue000" <= c["c"] <= "\uf8ff")


ZHUYIN_FONT_MARKS = ("注音", "ZhuYin", "Zhuyin", "zhuyin", "Bpmf", "BPMF", "bpmf", "Bopomofo")


def is_zhuyin_font(name: str) -> bool:
    """A font that draws zhuyin with each character, or only the zhuyin (a 國字注音 question: the text layer holds the
    answer, 「聖」, the page shows 「ㄕㄥˋ」). Text in such a font is left as it is (2026-12-29: 字旁注音 printed the answers of
    a test's 國字注音 questions). Names often come as UTF-8 read as Latin-1."""
    names = [name or ""]
    for enc in ("utf-8", "cp950"):              # Big5 too: Taiwanese Word documents store 「文鼎注音窄字」 that way (2026-12-30)
        try:
            names.append(name.encode("latin-1").decode(enc))
        except (UnicodeError, AttributeError):
            pass
    return any(m in n for n in names for m in ZHUYIN_FONT_MARKS)


def page_text(page, kind: str = "dict") -> dict:
    """page.get_text("dict" or "rawdict"), except on a page where the /ActualText tags pile characters up on one spot
    (2026-12-28: a Word export left half of some lines without zhuyin): there the glyphs are read one by one instead,
    when that gives no more unreadable characters (the tags are also how some PDFs give the right characters)."""
    flags = fitz.TEXTFLAGS_RAWDICT if kind == "rawdict" else fitz.TEXTFLAGS_DICT
    raw = page.get_text("rawdict")
    out = None
    if _stacked(raw):
        alt = page.get_text("rawdict", flags=fitz.TEXTFLAGS_RAWDICT | fitz.TEXT_IGNORE_ACTUALTEXT)
        if not _stacked(alt) and _odd(alt) <= _odd(raw):
            out = alt if kind == "rawdict" else page.get_text(kind, flags=flags | fitz.TEXT_IGNORE_ACTUALTEXT)
    if out is None:
        out = raw if kind == "rawdict" else page.get_text(kind, flags=flags)
    return _full_font_names(page, out)


def _full_font_names(page, data: dict) -> dict:
    """A span's font name comes cut short (「書法空白加框（注」 for 「書法空白加框（注音一）」, so the zhuyin font was not
    recognised and a 國字注音 question was answered, 2026-12-30): put back the page's full name it is the start of."""
    try:
        full = [f[3].split("+", 1)[-1] for f in page.get_fonts()]
    except Exception:
        return data
    known = {}
    for b in data.get("blocks", []):
        for l in b.get("lines", []):
            for sp in l.get("spans", []):
                n = sp.get("font", "")
                if n not in known and n in full:
                    known[n] = n                      # a whole name (「Calibri」 beside 「Calibri,Bold」): left alone
                if n not in known:
                    longer = sorted({x for x in full if x != n and n and x.startswith(n)})
                    # (several full names may fit: 「書法中楷加框（注」 is both 「…（注音一）」 and 「…（注音填空）」; one is
                    # taken when they all say the same about zhuyin, else the name stays as it came)
                    same = len({is_zhuyin_font(x) for x in longer}) == 1
                    known[n] = longer[0] if longer and same else n
                sp["font"] = known[n]
    return data


def extract_text_from_pdf(file_path: str) -> List[str]:
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"Cannot find the file: {file_path}")

    with fitz.open(file_path) as doc:
        res = [clean_text(page.get_text()) for page in doc]
    return res


# Keep Chinese full-width punctuation as is; don't let NFKC turn it half-width
KEEP_FULLWIDTH = set("，。、；：？！（）「」『』《》〈〉【】〔〕～…—‧·﹏")
# Also kept as they are (NFKC would break them): the ideographic space and full-width low line that make the blanks of a worksheet
# (「（　　　）」, 「＿＿＿」), circled numbers, vulgar fractions and ℃
KEEP_FULLWIDTH |= set("\u3000＿℃½⅓⅔¼¾⅛") | {chr(c) for c in range(0x2460, 0x2474)}


def clean_text(text: str) -> str:
    text = text.replace('\n', '')
    text = re.sub(r'[\x00-\x1f\x7f-\x9f]', '', text)
    text = ''.join(c if c in KEEP_FULLWIDTH else unicodedata.normalize('NFKC', c) for c in text)

    def _space(m):
        # Keep a single space between alphanumerics (Hello world), and between a word or number and Chinese (apple 蘋果,
        # 有 3 個: review 2026-12-28); remove all other whitespace
        before = text_[m.start() - 1] if m.start() > 0 else ''
        after = text_[m.end()] if m.end() < len(text_) else ''
        latin = lambda c: c.isascii() and c.isalnum()
        han = lambda c: '\u3400' <= c <= '\u9fff'
        keep = (latin(before) and latin(after)) or (latin(before) and han(after)) or (han(before) and latin(after))
        return ' ' if keep else ''

    text_ = text
    return re.sub(r'[^\S\u3000]+', _space, text)        # ideographic spaces are content (blanks), not layout
