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


def _count(raw: dict) -> int:
    return sum(1 for b in raw["blocks"] for l in b.get("lines", []) for s in l["spans"] for c in s["chars"] if not c["c"].isspace())


def _odd(raw: dict) -> int:
    """Characters that can't be read: private-use codes and the replacement character."""
    return sum(1 for b in raw["blocks"] for l in b.get("lines", []) for s in l["spans"] for c in s["chars"]
               if c["c"] == "\ufffd" or "\ue000" <= c["c"] <= "\uf8ff")


ZHUYIN_FONT_MARKS = ("注音", "ZhuYin", "Zhuyin", "zhuyin", "Bpmf", "BPMF", "bpmf", "Bopomofo")
# fonts that draw a character with a reading (2026-12-31): 書法中楷（破音二） with its second reading, a teacher's choice;
# StdKaiZuinnEG, 注音 in another spelling. 字旁注音 leaves them as they are; the other layouts write their text again as before
READING_FONT_MARKS = ("破音", "Zuinn")


def is_zhuyin_font(name: str, readings: bool = True) -> bool:
    """A font that draws zhuyin with each character, or only the zhuyin (a 國字注音 question: the text layer holds the
    answer, 「聖」, the page shows 「ㄕㄥˋ」). Text in such a font is left as it is (2026-12-29: 字旁注音 printed the answers of
    a test's 國字注音 questions). Names often come as UTF-8 read as Latin-1."""
    names = [name or ""]
    for enc in ("utf-8", "cp950"):              # Big5 too: Taiwanese Word documents store 「文鼎注音窄字」 that way (2026-12-30)
        try:
            names.append(name.encode("latin-1").decode(enc))
        except (UnicodeError, AttributeError):
            pass
    marks = ZHUYIN_FONT_MARKS + (READING_FONT_MARKS if readings else ())
    return any(m in n for n in names for m in marks)


def page_text(page, kind: str = "dict") -> dict:
    """page.get_text("dict" or "rawdict"), except on a page where the /ActualText tags pile characters up on one spot
    (2026-12-28: a Word export left half of some lines without zhuyin) or carry far more text than the glyphs drawn (text
    tagged on pictures): there the glyphs are read one by one instead, when that gives no more unreadable characters (the
    tags are also how some PDFs give the right characters)."""
    flags = fitz.TEXTFLAGS_RAWDICT if kind == "rawdict" else fitz.TEXTFLAGS_DICT
    key = _page_key(page)
    known = _SEEN.get(key) if key else None
    raw = page.get_text("rawdict") if known is None or kind == "rawdict" or known[1] else None
    if known is None:
        alt = page.get_text("rawdict", flags=fitz.TEXTFLAGS_RAWDICT | fitz.TEXT_IGNORE_ACTUALTEXT) or raw
        n_raw, n_alt = _count(raw), _count(alt)
        # tags whose text has no glyphs under it: Word's phonetic guide (注音標示) exported each word with its zhuyin as
        # a picture, tagged with the word's text at a made-up place and size; written again there it came out as big
        # characters all over the page (2026-12-31). Such text is no text of the page: only the glyphs drawn are read
        phantom = n_raw > n_alt + max(20, 0.3 * n_alt)
        use_alt = (phantom or _stacked(raw)) and not _stacked(alt) and _odd(alt) <= _odd(raw)
        hidden = _hidden(page)
        src = alt if use_alt else raw
        if hidden:
            src = _drop_hidden(src, hidden)
        looks = _zhuyin_by_look(page, _full_font_names(page, src))
        known = (use_alt, hidden, looks)
        if key:
            if len(_SEEN) > 500:
                _SEEN.clear()
            _SEEN[key] = known
    use_alt, hidden, looks = known
    out = None
    if hidden:                                 # read glyph by glyph, then put back together as the kind asked for
        src = page.get_text("rawdict", flags=fitz.TEXTFLAGS_RAWDICT | fitz.TEXT_IGNORE_ACTUALTEXT) if use_alt else raw
        out = _drop_hidden(src, hidden)
        if kind != "rawdict":
            out = _as_dict(out)
    elif use_alt:
        out = page.get_text(kind, flags=flags | fitz.TEXT_IGNORE_ACTUALTEXT)
    if out is None:
        out = raw if kind == "rawdict" else page.get_text(kind, flags=flags)
    out = _full_font_names(page, out)
    if looks:
        for b in out.get("blocks", []):
            for l in b.get("lines", []):
                for sp in l.get("spans", []):
                    if sp.get("font") in looks:
                        sp["font"] = sp["font"] + LOOKS_ZHUYIN
    return out


# what page_text found out about a page, kept for the page's next reading (a conversion reads a page several times, each
# time from a fresh copy of the file): (file, page, size of its contents) -> (read the glyphs, hidden runs, zhuyin fonts)
_SEEN: dict = {}


def _page_key(page):
    doc = getattr(page, "parent", None)
    if doc is None or not doc.name or doc.is_dirty:
        return None
    try:
        size = sum(len(doc.xref_stream(x) or b"") for x in page.get_contents())
    except Exception:
        return None
    return (doc.name, page.number, size, tuple(page.rect))


LOOKS_ZHUYIN = "（注音外觀）"
LOOK_INK = 0.08


def _dark(colour: int) -> bool:
    """Dark text (black, dark blue ...): light or coloured text on a picture can't be measured by its dark pixels."""
    r, g, b = (colour >> 16) & 255, (colour >> 8) & 255, colour & 255
    return 0.3 * r + 0.59 * g + 0.11 * b < 80


def _zhuyin_by_look(page, raw: dict) -> set:
    """Fonts that draw only zhuyin, told by their look when their name says nothing (「CIDFont+F4」: a 看注音寫國字 test
    whose text layer holds the answers, 2026-12-31): a character of theirs leaves little ink in its box. Measured on up
    to ten of the font's dark Chinese characters on the page (at least four different ones), other characters' boxes
    masked out; a font whose heavier ones (the 80th percentile) still stay under LOOK_INK of their box is taken as a
    zhuyin font. Taken wrongly, its characters stay as they are: no worse than without zhuyin."""
    from PIL import Image, ImageDraw
    chars, by, names = [], {}, {}
    for b in raw.get("blocks", []):
        for l in b.get("lines", []):
            for sp in l["spans"]:
                for c in sp["chars"]:
                    if c["c"].strip():
                        chars.append(fitz.Rect(c["bbox"]))
                        font = sp.get("font", "")
                        if "\u4e00" <= c["c"] <= "\u9fff" and not is_zhuyin_font(font) and _dark(sp.get("color", 0)):
                            by.setdefault(font, []).append(len(chars) - 1)
                            names.setdefault(font, set()).add(c["c"])
    out = set()
    if not hasattr(page, "get_pixmap"):
        return out
    for font, idx in by.items():
        if len(names[font]) < 4:               # a few characters (「一」「三」「長長」) say too little
            continue
        step = max(1, len(idx) // 10)
        inks = []
        for i in idx[::step][:10]:
            r = chars[i]
            if r.width < 2 or r.height < 2:
                continue
            near = [o for j, o in enumerate(chars) if j != i and o.intersects(r)]
            if sum((o & r).get_area() for o in near) > 0.5 * r.get_area():
                continue                       # (mostly under other characters: too little left to tell)
            k = 3
            pix = page.get_pixmap(matrix=fitz.Matrix(k, k), clip=r, colorspace=fitz.csGRAY, alpha=False)
            im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            draw = ImageDraw.Draw(im)
            for o in near:
                box = ((o.x0 - r.x0) * k, (o.y0 - r.y0) * k, (o.x1 - r.x0) * k, (o.y1 - r.y0) * k)
                draw.rectangle(box, fill=255)
            hist = im.histogram()
            inks.append(sum(hist[:128]) / max(1, im.width * im.height))
            if len(inks) == 3 and sorted(inks)[1] > 1.5 * LOOK_INK:
                break                          # plainly characters: no need to look further
        if inks:
            inks.sort()
            if inks[min(len(inks) - 1, int(0.8 * len(inks)))] < LOOK_INK:
                out.add(font)
    return out


def _hidden(page) -> list:
    """Where text was drawn and then covered: a shape filled or a picture placed later over the whole of a run of text,
    with nothing dark to be seen there (2026-12-31: a test's 「單位：公尺」, twice, under a white box; 字旁注音 wrote them on
    top). Returns the covered runs' boxes. (Read from the drawing log only: page.get_texttrace, which would give each
    character, crashes Python after a few thousand calls in PyMuPDF 1.27.2.2.)"""
    try:
        log = page.get_bboxlog()
    except Exception:
        return []
    later, out = [], []
    for i in range(len(log) - 1, -1, -1):
        kind, bb = log[i]
        r = fitz.Rect(bb)
        if kind in ("fill-path", "fill-image", "fill-shade") and r.width > 2 and r.height > 2:
            later.append(r)
        elif kind == "fill-text" and later and r.width >= 1 and r.height >= 1:
            inner = r + (1, 1, -1, -1) if r.width > 3 and r.height > 3 else r
            if not any(c.contains(inner) for c in later):
                continue
            clip = r & page.rect
            if clip.is_empty or clip.width < 1 or clip.height < 1:
                continue
            pix = page.get_pixmap(dpi=72, clip=clip, colorspace=fitz.csGRAY, alpha=False)
            if min(pix.samples, default=255) >= 160:     # nothing dark shows there: the text can't be seen
                out.append(r)
    return out


def _drop_hidden(raw: dict, hidden: list) -> dict:
    def seen(c):
        x0, y0, x1, y1 = c["bbox"]
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        return not any(r.x0 <= cx <= r.x1 and r.y0 <= cy <= r.y1 for r in hidden)
    for b in raw["blocks"]:
        for l in b.get("lines", []):
            for sp in l["spans"]:
                sp["chars"] = [c for c in sp["chars"] if seen(c)]
            l["spans"] = [sp for sp in l["spans"] if sp["chars"]]
        if "lines" in b:
            b["lines"] = [l for l in b["lines"] if l["spans"]]
    raw["blocks"] = [b for b in raw["blocks"] if "lines" not in b or b["lines"]]
    return raw


def _as_dict(raw: dict) -> dict:
    """A rawdict made a dict: each span's characters become its text, its box the box of what is left of them."""
    for b in raw["blocks"]:
        for l in b.get("lines", []):
            for sp in l["spans"]:
                chars = sp.pop("chars")
                sp["text"] = "".join(c["c"] for c in chars)
                sp["bbox"] = tuple(fitz.Rect(chars[0]["bbox"]).include_rect(fitz.Rect(chars[-1]["bbox"])))
                sp["origin"] = chars[0]["origin"]
            if l["spans"]:
                box = fitz.Rect(l["spans"][0]["bbox"])
                for sp in l["spans"][1:]:
                    box |= fitz.Rect(sp["bbox"])
                l["bbox"] = tuple(box)
        if b.get("lines"):
            box = fitz.Rect(b["lines"][0]["bbox"])
            for l in b["lines"][1:]:
                box |= fitz.Rect(l["bbox"])
            b["bbox"] = tuple(box)
    return raw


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
