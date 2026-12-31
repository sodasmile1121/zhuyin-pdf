"""Scanned pages: find the text on a page that is only a picture (Google Cloud Vision), and describe the scan so the
keep-page layout can write zhuyin text back on it.

The OCR result is turned into the structure PyMuPDF's page.get_text("dict") gives (blocks -> lines -> spans), so the
rest of the pipeline (reading order, columns, alignment, both layouts) treats scanned text like any other text.
Nothing here keeps anything: the caller decides what to cache (in memory only) and how many pages it may send."""
import hashlib
import io
import re
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from statistics import median
from typing import Callable, Dict, List, Optional

import fitz

OCR_DPI = 200                  # resolution of the picture sent for recognition: 10 pt text is about 28 px high
SCAN_MIN_IMAGE_SHARE = 0.3     # a page without text whose pictures cover at least this share of it may be a scan
GLYPH_HEIGHT = 0.9             # a Han character's ink is about this share of its font size
PARALLEL = 6                   # pages sent to the recognition service at the same time

BOPOMOFO = re.compile(r"[ㄅ-ㄯㆠ-ㆿˊˇˋ˙]")
ZY_LETTER = re.compile(r"[ㄅ-ㄩㆠ-ㆿ]")
TONES = "ˊˇˋ˙"


_FONT = None
_S2T = None


def _traditional(c: str) -> str:
    """A Simplified character the service sometimes returns (鲜 for 鮮): our font has no glyph for it, so it is turned into
    its Traditional form (only characters the font lacks, so 干 or 发 with several Traditional forms are never touched)."""
    global _FONT, _S2T
    if _FONT is None:
        import os
        _FONT = fitz.Font(fontfile=os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "NotoSansTC-Regular.ttf"))
        from opencc import OpenCC
        _S2T = OpenCC("s2t")
    if not HAN.match(c) or _FONT.has_glyph(ord(c)):
        return c
    t = _S2T.convert(c)
    return t if len(t) == 1 and _FONT.has_glyph(ord(t)) else c


def _ocr_noise(text: str) -> str:
    """A tone mark with no zhuyin letter beside it is a speck read as one; a lone ㄧ among characters is 一; a Simplified
    character the font lacks becomes Traditional."""
    text = "".join(_traditional(c) for c in text)
    letters = ZY_LETTER.findall(text)
    if len(letters) == 1 and letters[0] == "ㄧ":
        text = text.replace("ㄧ", "一")
    text = re.sub(r"(?<=[\u4e00-\u9fff])[-－—–─‐](?=[\u4e00-\u9fff])", "一", text)   # 「第-次」: 一 read as a dash
    # tone marks typed after zhuyin letters come back as look-alike punctuation (ㄅㄚ˙ read as ㄅㄚ')
    text = re.sub(r"(?<=[ㄅ-ㄩ])['’‘＇·・•]", "˙", text)
    text = re.sub(r"(?<=[ㄅ-ㄩ])[´]", "ˊ", text)
    text = re.sub(r"(?<=[ㄅ-ㄩ])[`｀]", "ˋ", text)
    # a slash between two readings read as one more tone mark (「ㄓㄠˊˊ ㄓㄜ」 for 「ㄓㄠˊ／ㄓㄜ」)
    text = re.sub(r"(?<=[ˊˇˋ˙])[\s\u3000]*[ˊˋ/／][\s\u3000]*(?=[ㄅ-ㄩ˙])", "／", text)
    out = []
    for i, c in enumerate(text):
        if c in TONES and not ((i > 0 and ZY_LETTER.match(text[i - 1])) or (i + 1 < len(text) and ZY_LETTER.match(text[i + 1]))):
            continue
        out.append(c)
    return "".join(out)


def has_zhuyin(lines) -> bool:
    """Text that already carries zhuyin beside its characters (a textbook page): most of its characters are followed straight
    away by zhuyin letters (小ㄒㄧㄠˇ熊ㄒㄩㄥˊ). Zhuyin that is part of the text itself (a zhuyin practice sheet, the
    choices of 「長（ㄓㄤˇ／ㄔㄤˊ）」) does not count: such text is written back, the characters get zhuyin and the zhuyin
    symbols stay as they are (author's request 2026-12-27)."""
    text = "".join(l["text"] for l in lines)
    han = [i for i, c in enumerate(text) if HAN.match(c)]
    followed = sum(1 for i in han if i + 1 < len(text) and ZY_LETTER.match(text[i + 1]))
    return followed >= 3 and followed >= 0.5 * len(han)
def zhuyin_between(page, lines, fine: list) -> bool:
    """Text printed with zhuyin the service did not read (too small in a phone's photo; 2026-12-31: a test set in a
    zhuyin font came back with the old zhuyin half covered beside the new): there is ink in the gaps between its
    characters, where plain text has none. At least four gaps a character wide enough, seven in ten of them inked.
    fine: [the page at 144 dpi, grey], rendered the first time it is needed."""
    gaps = inked = 0
    for ln in lines:
        cs = [(c, fitz.Rect(b)) for c, b in ln.get("chars", []) if b]
        for (a, ra), (b, rb) in zip(cs, cs[1:]):
            if not (HAN.match(a) and HAN.match(b)):
                continue
            g = fitz.Rect(ra.x1 + 0.5, ra.y0, rb.x0 - 0.5, ra.y1)
            if g.width < 0.15 * ra.height or g.width > 1.5 * ra.height:
                continue
            if not fine:
                fine.append(page.get_pixmap(dpi=144, colorspace=fitz.csGRAY, alpha=False))
            pix = fine[0]
            k = 2
            w, h, sm = pix.width, pix.height, pix.samples
            dark = 0
            for y in range(max(0, int(g.y0 * k)), min(h, int(g.y1 * k) + 1)):
                for x in range(max(0, int(g.x0 * k)), min(w, int(g.x1 * k) + 1)):
                    dark += sm[y * w + x] < 110
            gaps += 1
            inked += dark >= 3
    return gaps >= 4 and inked >= 0.7 * gaps


HAN = re.compile(r"[㐀-鿿\U00020000-\U0002ffff]")
OPENING = "（(「『【〈《"
CLOSING = "）)」』】〉》"
# half-width punctuation the recognition service gives back, put back to the full-width forms Chinese text uses
FULLWIDTH = {",": "，", ":": "：", ";": "；", "(": "（", ")": "）", "!": "！", "?": "？", "<": "〈", ">": "〉"}


def needs_ocr(page) -> bool:
    """A page with no text layer whose pictures cover much of it (a scan, a photo of a page, or a full-page picture)."""
    if page.get_text("text").strip():
        return False
    area = page.rect.width * page.rect.height
    covered = sum(fitz.Rect(i["bbox"]).get_area() for i in page.get_image_info())
    return covered >= SCAN_MIN_IMAGE_SHARE * area


def page_picture(page) -> bytes:
    """The page as a grey JPEG for recognition (colour adds nothing for reading text and doubles the size)."""
    pix = page.get_pixmap(dpi=OCR_DPI, colorspace=fitz.csGRAY, alpha=False)
    return pix.tobytes("jpeg", jpg_quality=85)


def picture_key(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------- the recognition service ----------------

class VisionClient:
    """Google Cloud Vision, DOCUMENT_TEXT_DETECTION with a Traditional Chinese hint. Credentials come from the environment
    (Cloud Run's service account; locally the developer's gcloud login, billed to `project`)."""
    URL = "https://vision.googleapis.com/v1/images:annotate"

    def __init__(self, project: str = "", token_cmd: str = ""):
        self.project = project
        self.token_cmd = token_cmd          # local development only: a command that prints an access token (gcloud auth print-access-token)
        self._session = None

    def _authed(self):
        if self._session is None and self.token_cmd:
            import shlex, subprocess, requests
            token = subprocess.run(shlex.split(self.token_cmd), capture_output=True, text=True, timeout=30).stdout.strip()
            self._session = requests.Session()
            self._session.headers.update({"Authorization": "Bearer " + token})
            if self.project:
                self._session.headers["x-goog-user-project"] = self.project
        if self._session is None:
            import google.auth
            from google.auth.transport.requests import AuthorizedSession
            creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
            if self.project and not getattr(creds, "service_account_email", None) and hasattr(creds, "with_quota_project"):
                creds = creds.with_quota_project(self.project)        # a person's login needs a project to bill the call to
            self._session = AuthorizedSession(creds)
        return self._session

    def annotate(self, picture: bytes) -> dict:
        import base64
        body = {"requests": [{"image": {"content": base64.b64encode(picture).decode()},
                              "features": [{"type": "DOCUMENT_TEXT_DETECTION"}],
                              "imageContext": {"languageHints": ["zh-Hant"]}}]}
        r = self._authed().post(self.URL, json=body, timeout=20)
        r.raise_for_status()
        resp = r.json()["responses"][0]
        if "error" in resp:
            raise RuntimeError(resp["error"].get("message", "vision error"))
        return resp


# ---------------- from the service's answer to lines on the page ----------------

def _box(b: dict, k: float, turn=None) -> tuple:
    """A symbol's box in page coordinates; turn(x, y) first straightens a point of a tilted scan."""
    vs = b.get("vertices", [])
    pts = [(v.get("x", 0), v.get("y", 0)) for v in vs] or [(0, 0)]
    if turn is not None:
        pts = [turn(x, y) for x, y in pts]
    xs, ys = [x for x, _ in pts], [y for _, y in pts]
    return (min(xs) * k, min(ys) * k, max(xs) * k, max(ys) * k)


def text_turn(resp: dict) -> int:
    """How far the page must be turned clockwise (0, 90, 180 or 270 degrees) for most of its text to read upright. The
    service gives each character's corners in reading order (0 is the top left of the character as read), so the
    direction from corner 0 to corner 1 is the way the text runs on the picture."""
    votes = {0: 0, 90: 0, 180: 0, 270: 0}
    pages = resp.get("fullTextAnnotation", {}).get("pages", [])
    for block in (pages[0].get("blocks", []) if pages else []):
        for para in block.get("paragraphs", []):
            for word in para.get("words", []):
                for sym in word.get("symbols", []):
                    vs = sym.get("boundingBox", {}).get("vertices", [])
                    if len(vs) != 4:
                        continue
                    dx = vs[1].get("x", 0) - vs[0].get("x", 0)
                    dy = vs[1].get("y", 0) - vs[0].get("y", 0)
                    if abs(dx) >= abs(dy):
                        votes[0 if dx > 0 else 180] += 1
                    else:               # running down the picture: turned a quarter clockwise, so turn it back (270)
                        votes[270 if dy > 0 else 90] += 1
    total = sum(votes.values())
    best = max(votes, key=votes.get)
    return best if total >= 20 and votes[best] >= 0.6 * total else 0


def turn_response(resp: dict, turn: int) -> dict:
    """The service's answer as it would be for the picture turned clockwise by `turn` degrees (the corners keep their
    reading order, so they stay the corners of the upright character)."""
    import copy
    if not turn:
        return resp
    resp = copy.deepcopy(resp)
    pages = resp.get("fullTextAnnotation", {}).get("pages", [])
    if not pages:
        return resp
    w, h = pages[0].get("width", 0), pages[0].get("height", 0)
    move = {90: lambda x, y: (h - y, x), 180: lambda x, y: (w - x, h - y), 270: lambda x, y: (y, w - x)}[turn]

    def fix(node):
        for v in node.get("boundingBox", {}).get("vertices", []):
            v["x"], v["y"] = move(v.get("x", 0), v.get("y", 0))
    for block in pages[0].get("blocks", []):
        fix(block)
        for para in block.get("paragraphs", []):
            fix(para)
            for word in para.get("words", []):
                fix(word)
                for sym in word.get("symbols", []):
                    fix(sym)
    if turn in (90, 270):
        pages[0]["width"], pages[0]["height"] = h, w
    return resp


def turn_pages(in_path: str, out_path: str, turns: Dict[int, int]) -> None:
    """A copy of the PDF with the given pages (1-based) turned clockwise and the turn made part of the page, so the page
    and its picture are upright (a scan saved sideways, or one whose /Rotate points the wrong way)."""
    with fitz.open(in_path) as doc:
        for no, turn in turns.items():
            page = doc[no - 1]
            page.set_rotation((page.rotation + turn) % 360)
            page.remove_rotation()
        doc.save(out_path, garbage=3, deflate=True)


SKEW_MIN, SKEW_MAX = 0.3, 10.0     # degrees: a tilt smaller than this is left alone, a bigger one is not a tilted scan


def skew_angle(resp: dict) -> float:
    """How far the scan is tilted (degrees; positive: lines run down to the right), from the slope of its lines of text."""
    import math
    pages = resp.get("fullTextAnnotation", {}).get("pages", [])
    slopes = []
    for block in (pages[0].get("blocks", []) if pages else []):
        for para in block.get("paragraphs", []):
            row = []
            for word in para.get("words", []):
                for sym in word.get("symbols", []):
                    vs = sym.get("boundingBox", {}).get("vertices", [])
                    if len(vs) == 4:
                        row.append((sum(v.get("x", 0) for v in vs) / 4, sum(v.get("y", 0) for v in vs) / 4))
                    if sym.get("property", {}).get("detectedBreak", {}).get("type") in ("EOL_SURE_SPACE", "LINE_BREAK"):
                        slopes += _slope(row)
                        row = []
            slopes += _slope(row)
    if not slopes:
        return 0.0
    slopes.sort()
    return math.degrees(math.atan(slopes[len(slopes) // 2]))


def _slope(row) -> list:
    if len(row) < 4 or row[-1][0] - row[0][0] < 80:
        return []
    n = len(row)
    mx, my = sum(x for x, _ in row) / n, sum(y for _, y in row) / n
    sxx = sum((x - mx) ** 2 for x, _ in row)
    return [sum((x - mx) * (y - my) for x, y in row) / sxx] if sxx else []


def _turner(resp: dict, angle: float):
    """The rotation that straightens the picture by `angle` (as Pillow's rotate(angle) does, around the centre)."""
    import math
    page = resp["fullTextAnnotation"]["pages"][0]
    cx, cy = page.get("width", 0) / 2, page.get("height", 0) / 2
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return lambda x, y: (cx + (x - cx) * c + (y - cy) * s, cy - (x - cx) * s + (y - cy) * c)


def _fullwidth(chars: list) -> list:
    """Put back the full-width punctuation of Chinese text (7:30 and 1. stay as they are)."""
    out = []
    for i, (c, box) in enumerate(chars):
        if c in FULLWIDTH:
            prev = next((x for x, _ in reversed(chars[:i]) if x != " "), "")
            nxt = next((x for x, _ in chars[i + 1:] if x != " "), "")
            cjk = lambda x: bool(x) and (HAN.match(x) or x in OPENING + CLOSING + "，。、；：？！")
            alone = not prev and not nxt                     # punctuation on its own: from Chinese text, since it was read as such
            if alone or cjk(prev) or cjk(nxt) or (c in "()<>" and not (prev.isascii() and prev.isalnum() and nxt.isascii() and nxt.isalnum())):
                c = FULLWIDTH[c]
        out.append((c, box))
    return out


def _line(chars: list, block_id: int, para_id: int) -> Optional[dict]:
    chars = [(c, b) for c, b in chars if c]
    if not chars:
        return None
    boxes = [b for _, b in chars if b]
    hs = [b[3] - b[1] for c, b in chars if b and HAN.match(c)] or [b[3] - b[1] for b in boxes]
    h = median(hs)
    # a gap wider than one and a half characters is a blank left for writing (「（　　　）」): keep it as ideographic spaces
    # (a space between zhuyin syllables, 「ㄇㄚ ㄇㄚ」, stays as an ideographic space)
    text, prev, zy_space = "", None, False
    for c, b in chars:
        if c == " ":
            if text and text[-1].isascii() and text[-1] != " ":
                text += " "
            zy_space = bool(text) and bool(BOPOMOFO.match(text[-1]))
            continue
        if prev and b and b[0] - prev[2] > 1.5 * h:
            text += "　" * max(1, round((b[0] - prev[2]) / h))
        elif zy_space and BOPOMOFO.match(c):
            text += "　"
        zy_space = False
        text += c
        prev = b or prev
    bbox = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
    return {"text": _ocr_noise(text.strip(" ")), "bbox": bbox, "char_h": h, "block": block_id, "para": para_id,
            "chars": [(c, b) for c, b in chars if c != " "]}


def lines_from_vision(resp: dict, dpi: int = OCR_DPI, angle: float = 0.0) -> List[dict]:
    """Lines of text in page coordinates (pt): {"text", "bbox", "char_h", "block", "para", "chars"}.
    angle: the scan's tilt (skew_angle); the lines are given as they lie on the straightened page (straighten_pages)."""
    k = 72.0 / dpi
    turn = _turner(resp, angle) if angle else None
    pages = resp.get("fullTextAnnotation", {}).get("pages", [])
    lines = []
    for bi, block in enumerate(pages[0].get("blocks", []) if pages else []):
        if block.get("blockType", "TEXT") != "TEXT":
            continue
        for pi, para in enumerate(block.get("paragraphs", [])):
            cur = []
            for word in para.get("words", []):
                for sym in word.get("symbols", []):
                    cur.append((sym.get("text", ""), _box(sym.get("boundingBox", {}), k, turn)))
                    brk = sym.get("property", {}).get("detectedBreak", {}).get("type")
                    if brk in ("EOL_SURE_SPACE", "LINE_BREAK"):
                        cur.append(("\n", None))
                    elif brk in ("SPACE", "SURE_SPACE"):
                        cur.append((" ", None))
            # split at the line breaks (a piece on the same row to the right may be the next column: it stays a line of its
            # own; the blank between brackets is put back by _join_brackets)
            merged, row = [], []
            for c, b in cur:
                if c == "\n":
                    if row:
                        merged.append(row)
                    row = []
                else:
                    row.append((c, b))
            if row:
                merged.append(row)
            for r in merged:
                ln = _line(_fullwidth(r), bi, pi)
                if ln:
                    lines.append(ln)
    return _blank_brackets(_close_quotes(_join_brackets(_short_heads(_number_one(_split_vertical(lines))))))


PAIRS = (("「", "」"), ("『", "』"), ("（", "）"))


def _blank_brackets(lines: List[dict]) -> List[dict]:
    """Empty brackets on a worksheet are a blank to write in (the service often closes them up): 「（）」 -> 「（　　　）」."""
    for ln in lines:
        ln["text"] = ln["text"].replace("（）", "（\u3000\u3000\u3000）")
    return lines


def _close_quotes(lines: List[dict]) -> List[dict]:
    """A closing quote at the very end of a paragraph (「……走吧！」) is sometimes not recognised: when a paragraph opens more
    quotes than it closes, the missing ones are added at its end, and its last line is covered a character further right
    (so the quote left on the scan doesn't stay there on its own)."""
    paras = {}
    for ln in lines:
        paras.setdefault((ln["block"], ln["para"]), []).append(ln)
    for ls in paras.values():
        text = "".join(l["text"] for l in ls)
        missing = "".join(close * (text.count(open_) - text.count(close)) for open_, close in PAIRS
                          if text.count(open_) > text.count(close))
        if missing:
            ls[-1]["text"] += missing
            ls[-1]["reach"] = len(missing)             # characters to cover beyond the recognised end
    return lines


def _same_row(a: list, b: list) -> bool:
    ba = [x for _, x in a if x]
    bb = [x for _, x in b if x]
    if not ba or not bb:
        return False
    ay0, ay1 = min(x[1] for x in ba), max(x[3] for x in ba)
    by0, by1 = min(x[1] for x in bb), max(x[3] for x in bb)
    overlap = min(ay1, by1) - max(ay0, by0)
    return overlap > 0.5 * min(ay1 - ay0, by1 - by0) and min(x[0] for x in bb) > max(x[2] for x in ba) - 1


PUNCT = set(CLOSING + OPENING + "。，、；：！？…‧·")


DASHES = set("-－—–─‐ー")


def _number_one(lines: List[dict]) -> List[dict]:
    """「一、」 at the start of a heading often comes back as a lone dash (and the 、 is lost): a dash with text on its right
    on the same row becomes 一 (with 、 when the gap leaves room for it), joined to that text."""
    gone = set()
    for i, ln in enumerate(lines):
        if len(ln["text"]) != 1 or ln["text"] not in DASHES:
            continue
        right = [(j, o) for j, o in enumerate(lines) if j != i and j not in gone and o["text"]
                 and _same_row([(None, ln["bbox"])], [(None, o["bbox"])]) and 0 <= o["bbox"][0] - ln["bbox"][2] < 2.5 * o["char_h"]]
        if not right:
            continue
        j, host = min(right, key=lambda jo: jo[1]["bbox"][0])
        gap = host["bbox"][0] - ln["bbox"][2]
        host["text"] = "一" + ("、" if gap > 0.8 * host["char_h"] else "") + host["text"]
        b, c = host["bbox"], ln["bbox"]
        host["bbox"] = (c[0], min(b[1], c[1] - 0.4 * host["char_h"]), b[2], b[3])     # the 一 sits at mid-height: reach up
        host["chars"] = ln["chars"] + host["chars"]
        gone.add(i)
    return [ln for i, ln in enumerate(lines) if i not in gone]


def _short_heads(lines: List[dict]) -> List[dict]:
    """A piece of one or two characters read on its own just left of a line on the same row (「四、」 before 「閱讀測驗」)
    takes that line's character height: the service's boxes hug the strokes, so a flat 四 or 一 measured alone looked like
    small print and came out at half the size of the heading it starts."""
    for ln in lines:
        if not 1 <= len(HAN.findall(ln["text"])) <= 2 or len(ln["text"].replace(" ", "")) > 3:
            continue
        right = [o for o in lines if o is not ln and len(HAN.findall(o["text"])) >= 3
                 and _same_row([(None, ln["bbox"])], [(None, o["bbox"])])
                 and 0 <= o["bbox"][0] - ln["bbox"][2] < 2.5 * o["char_h"]]
        if right:
            host = min(right, key=lambda o: o["bbox"][0])
            if ln["char_h"] < 0.8 * host["char_h"]:
                ln["char_h"] = host["char_h"]
    return lines


def _join_brackets(lines: List[dict]) -> List[dict]:
    """A blank between brackets (「一道（　　　）。」) often comes back as two pieces, and punctuation sometimes as a piece of
    its own. A piece that starts with closing punctuation goes back onto the line just left of it on the same row (after
    an opening bracket the gap is a blank kept as ideographic spaces; otherwise it must be less than a character); a piece
    of punctuation only, with nothing just left of it, goes onto the start of the line just right of it. The lines keep
    their order (it is the reading order within a paragraph)."""
    gone = set()
    row = lambda a, b: _same_row([(None, a["bbox"])], [(None, b["bbox"])])
    for i in sorted(range(len(lines)), key=lambda i: lines[i]["bbox"][0]):
        ln = lines[i]
        if not ln["text"] or (ln["text"][0] not in CLOSING + "。，、；：！？" and not set(ln["text"]) <= PUNCT):
            continue
        h = ln["char_h"]
        left = [(j, o) for j, o in enumerate(lines) if j != i and j not in gone and o["text"] and row(o, ln)
                and o["bbox"][2] <= ln["bbox"][0] + 1
                and ln["bbox"][0] - o["bbox"][2] < (12 * o["char_h"] if o["text"][-1] in OPENING else 1.2 * max(h, o["char_h"]))]
        if left:
            j, host = max(left, key=lambda jo: jo[1]["bbox"][2])        # the nearest one to the left
            gap = ln["bbox"][0] - host["bbox"][2]
            host["text"] += ("\u3000" * max(1, round(gap / host["char_h"])) if gap > 1.5 * host["char_h"] else "") + ln["text"]
            host["chars"] = host["chars"] + ln["chars"]
        elif set(ln["text"]) <= PUNCT:
            right = [(j, o) for j, o in enumerate(lines) if j != i and j not in gone and o["text"] and row(o, ln)
                     and o["bbox"][0] >= ln["bbox"][2] - 1 and o["bbox"][0] - ln["bbox"][2] < 1.2 * max(h, o["char_h"])]
            # punctuation pushed onto a row of its own, below a line and at its left edge (「……麵包」 / 「。」): it ends that line
            # (only when nothing else is on its row: a row that starts with 「，」 and runs on is no such row)
            alone = not any(j != i and j not in gone and o["text"] and row(o, ln) for j, o in enumerate(lines))
            above = [(j, o) for j, o in enumerate(lines) if alone and j != i and j not in gone and o["text"]
                     and 0 <= ln["bbox"][1] - o["bbox"][3] < 1.6 * o["char_h"] and abs(ln["bbox"][0] - o["bbox"][0]) < 1.5 * o["char_h"]
                     and not set(o["text"]) <= PUNCT]
            if right:
                j, host = min(right, key=lambda jo: jo[1]["bbox"][0])
                host["text"] = ln["text"] + host["text"]
                host["chars"] = ln["chars"] + host["chars"]
            elif above:                                # its text ends the line above; the mark itself is only covered
                j, host = max(above, key=lambda jo: jo[1]["bbox"][3])
                host["text"] += ln["text"]
                host["cover"] = host.get("cover", []) + [tuple(fitz.Rect(ln["bbox"]) + (-1.5, -1.5, 1.5, 1.5))]
                gone.add(i)
                continue
            else:
                continue
        else:
            continue
        b, c = host["bbox"], ln["bbox"]
        host["bbox"] = (min(b[0], c[0]), min(b[1], c[1]), max(b[2], c[2]), max(b[3], c[3]))
        gone.add(i)
    return [ln for i, ln in enumerate(lines) if i not in gone]


def _split_vertical(lines: List[dict]) -> List[dict]:
    """A column of characters read top to bottom becomes one line per character, so the layout recognises vertical text
    (and leaves it as it is)."""
    out = []
    for ln in lines:
        x0, y0, x1, y1 = ln["bbox"]
        if len(ln["chars"]) >= 2 and (y1 - y0) > 1.8 * (x1 - x0):
            for c, b in ln["chars"]:
                out.append(dict(ln, text=c, bbox=b, chars=[(c, b)]))
        else:
            out.append(ln)
    return out


LIST_ITEM = re.compile(r"^\s*(\d+\s*[.、．)）]|[（(][一二三四五六七八九十\d]+[）)]|[一二三四五六七八九十]+、|[①-⑳])")


def _centred_pair(a: dict, b: dict) -> bool:
    """Two lines one under the other, centred on the same axis but starting at different places: lines of a centred poem
    (「雨落在荷葉上，」 / 「咚咚，咚咚；」), each a line of its own, not one paragraph wrapped."""
    h = max(a["char_h"], b["char_h"])
    ca, cb = (a["bbox"][0] + a["bbox"][2]) / 2, (b["bbox"][0] + b["bbox"][2]) / 2
    return (abs(ca - cb) <= 0.5 * h and abs(a["bbox"][0] - b["bbox"][0]) >= 0.4 * h
            and 0 <= b["bbox"][1] - a["bbox"][3] <= 2.5 * h)


def text_dict(lines: List[dict]) -> dict:
    """The lines as page.get_text("dict") would give them: one block per paragraph of the recognition service, except that
    a line starting with a list marker (「2.」「（一）」「三、」) starts a block of its own, and lines of one paragraph that sit
    side by side (labels on one row 「班級：　座號：」, or two columns read as one) go to separate blocks, each keeping the
    lines below it."""
    # a line of a paragraph that stops well short of the paragraph's right edge, with a line under it, was broken there on
    # purpose (a poem or a song's lines 「拆散我們」 / 「也奪走了你的勇氣」): a wrapped Chinese line runs to the edge
    # (the edge of its own column: lines of the paragraph above or below it, not a column beside it)
    def short(l):
        x0, x1 = l["bbox"][0], l["bbox"][2]
        same = [o["bbox"][2] for o in lines if (o["block"], o["para"]) == (l["block"], l["para"])
                and min(x1, o["bbox"][2]) - max(x0, o["bbox"][0]) > 0.5 * min(x1 - x0, o["bbox"][2] - o["bbox"][0])]
        return x1 < max(same + [x1]) - 2.5 * l["char_h"]
    groups, item, prev = {}, {}, {}
    for ln in lines:
        para = (ln["block"], ln["para"])
        if para in item and (LIST_ITEM.match(ln["text"]) or _centred_pair(prev[para], ln) or short(prev[para])):
            item[para] += 1
        prev[para] = ln
        item.setdefault(para, 0)
        key = para + (item[para],)
        cols = groups.setdefault(key, [])
        x0, x1 = ln["bbox"][0], ln["bbox"][2]
        home = next((c for c in cols if min(x1, c["x1"]) - max(x0, c["x0"]) > 0.5 * min(x1 - x0, c["x1"] - c["x0"])), None)
        if home is None:
            home = {"x0": x0, "x1": x1, "lines": []}
            cols.append(home)
        home["x0"], home["x1"] = min(home["x0"], x0), max(home["x1"], x1)
        home["lines"].append(ln)
    # a paragraph the service cut into pieces at its lines (widely spaced text): the previous piece runs to the right edge of
    # its column, the next starts at the same left edge, with characters of about the same size, within two lines below
    pieces = [c for cols in groups.values() for c in cols]
    right = max((c["x1"] for c in pieces), default=0)
    joined = []
    for c in pieces:
        p = joined[-1] if joined else None
        if p is not None:
            last, first = p["lines"][-1], c["lines"][0]
            hh = last["char_h"]
            col_right = max(q["x1"] for q in pieces if min(q["x1"], p["x1"]) - max(q["x0"], p["x0"]) > 0) if pieces else right
            if (last["bbox"][2] >= col_right - 1.5 * hh and abs(first["bbox"][0] - p["x0"]) <= 1.0 * hh
                    and abs(first["char_h"] - hh) <= 0.2 * hh and 0 <= first["bbox"][1] - last["bbox"][3] <= 2.0 * hh
                    and not LIST_ITEM.match(first["text"]) and not _centred_pair(last, first)):
                p["lines"] += c["lines"]
                p["x1"] = max(p["x1"], c["x1"])
                continue
        joined.append(c)
    # the measured height of the characters wavers a little from line to line: sizes within a tenth of the page's usual one
    # are that size (a poem's lines would otherwise come out at 17.2, 18 and 18.4 pt)
    weights = Counter()
    for ln in lines:
        weights[round(ln["char_h"], 1)] += len(ln["text"])
    usual = weights.most_common(1)[0][0] if weights else 0
    common = sorted(v for v, n in weights.items() for _ in range(n) if abs(v - usual) <= 0.1 * usual)
    usual = common[len(common) // 2] if common else usual
    size = lambda ln: round((usual if abs(ln["char_h"] - usual) <= 0.1 * usual else ln["char_h"]) / GLYPH_HEIGHT, 1)
    out = []
    for cols in [joined]:
        for c in cols:
            ls = [{"bbox": ln["bbox"], "dir": (1.0, 0.0), "spans": [{"text": ln["text"], "size": size(ln),
                                                                      "bbox": ln["bbox"]}]} for ln in c["lines"]]
            bb = (min(l["bbox"][0] for l in ls), min(l["bbox"][1] for l in ls), max(l["bbox"][2] for l in ls), max(l["bbox"][3] for l in ls))
            out.append({"type": 0, "bbox": bb, "lines": ls})
    return {"blocks": out}


# ---------------- what else is on the scan ----------------

LAYOUT_DPI = 36             # 2 pt per pixel: enough to find pictures, lines and frames
INK_LEVEL = 24              # difference from the paper colour (in any of R, G, B) above which a pixel is ink, not paper
EDGE_BAND = 18              # ink entirely this close to the edge of a scan (pt) is the scanner's edge, not the page
BUSY_SHARE = 0.12          # more than this share of neighbouring pixels around a paragraph differ: it sits on a picture
PICTURE_PAGE_EDGE = 0.3     # this share of the page's edges in a picture: a picture book's page
TABLE_DENSITY = 0.3         # a frame of thin lines (little ink for its size: a solid drawing has far more) ...
TABLE_MIN_LINES = 2         # ... around at least this many lines of text is a table: left as it is, like bordered tables


@dataclass
class ScanLayout:
    lines: List[dict]                                     # lines to rewrite (white-paper text)
    kept_lines: List[dict]                                # lines left as they are on the scan (tables, on pictures, zhuyin already there)
    obstacles: List[fitz.Rect] = field(default_factory=list)   # pictures and drawings on the scan: text must not grow onto them
    tables: List[fitz.Rect] = field(default_factory=list)
    frames: List[fitz.Rect] = field(default_factory=list)      # thin outlines around text (speech bubbles, answer boxes)
    paper: Dict[int, tuple] = field(default_factory=dict)      # per rewritten line (index in lines): the paper colour under it (0-1 RGB)
    kept_regions: int = 0
    picture_page: bool = False                                 # a picture to the page's edges (a picture book): text goes on it
    table_cells: List[tuple] = field(default_factory=list)     # [(table rect, [cell rects])] found from the table's lines
    table_lines: List[tuple] = field(default_factory=list)     # [(line, paper colour)]: the text in the tables
    templates: List[dict] = field(default_factory=list)        # fill-in template lines: kept, zhuyin added beside their characters
    unread_cells: List[fitz.Rect] = field(default_factory=list)  # table cells with print in them but no text read (a lone 傘)


_ANALYSED: Dict[tuple, "ScanLayout"] = {}


def analyse_scan(page, lines: List[dict]) -> ScanLayout:
    """What is on a scanned page around its recognised lines (see ScanLayout). The same page with the same lines is analysed
    once per process: a conversion looks for unread table cells first, then lays the page out."""
    # (by file and page: the two looks open the file separately; a document made in memory has no name, only itself)
    key = (page.parent.name or id(page.parent), page.number, tuple((l["text"], tuple(l["bbox"])) for l in lines))
    if key not in _ANALYSED:
        if len(_ANALYSED) > 64:
            _ANALYSED.clear()
        _ANALYSED[key] = _analyse_scan(page, lines)
    return _ANALYSED[key]


def _analyse_scan(page, lines: List[dict]) -> ScanLayout:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    # its own copies: the lines are worked on below (marks covered, a full stop put back), and the same lines are analysed
    # more than once (the conversion first looks for unread table cells, then lays the page out)
    lines = [dict(l, chars=list(l["chars"]), cover=list(l.get("cover", []))) for l in lines]
    fine = []                                  # the page at 144 dpi, when a paragraph's gaps are looked at
    pix = page.get_pixmap(dpi=2 * LAYOUT_DPI, colorspace=fitz.csRGB, alpha=False)
    big = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    w, h, k = pix.width // 2, pix.height // 2, LAYOUT_DPI / 72.0
    small = big.resize((w, h), Image.BOX)
    s = small.tobytes()
    px = lambda x, y: (s[(y * w + x) * 3], s[(y * w + x) * 3 + 1], s[(y * w + x) * 3 + 2])
    # the paper is what the text sits on: the colour right around the lines of text (not the most common light colour of
    # the page, which on a picture book can be the sky)
    near = []
    for ln in lines:
        x0, y0, x1, y1 = (max(0, int(v * k)) for v in (ln["bbox"][0] - 4, ln["bbox"][1] - 4, ln["bbox"][2] + 4, ln["bbox"][3] + 4))
        x1, y1 = min(w - 1, x1), min(h - 1, y1)
        near += [px(x, y) for x in range(x0, x1 + 1) for y in (y0, y1)] + [px(x, y) for y in range(y0, y1 + 1) for x in (x0, x1)]
    light = [c for c in near if sum(c) > 3 * 150] or [px(x, y) for y in range(0, h, 2) for x in range(0, w, 2) if sum(px(x, y)) > 3 * 150]
    if light:
        common = Counter((c[0] // 8, c[1] // 8, c[2] // 8) for c in light).most_common(1)[0][0]
        close = [c for c in light if (c[0] // 8, c[1] // 8, c[2] // 8) == common]
        paper = tuple(sorted(c[i] for c in close)[len(close) // 2] for i in range(3))
    else:
        paper = (255, 255, 255)

    def cell(r):
        return (max(0, int(r[0] * k) - 1), max(0, int(r[1] * k) - 1), min(w - 1, int(r[2] * k) + 1), min(h - 1, int(r[3] * k) + 1))
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    for ln in lines:                                 # with a margin: a bold copy's strokes spill a little past the boxes
        m = 0.3 * ln["char_h"]
        draw.rectangle(cell((ln["bbox"][0] - m, ln["bbox"][1] - m, ln["bbox"][2] + m, ln["bbox"][3] + m)), fill=255)
    text_mask = bytearray(v // 255 for v in mask.tobytes())
    # ink: what differs clearly from the paper, found at twice the resolution and thickened a little before scaling down,
    # so a thin, faint line (a table's grid on a rough scan) is not lost
    r, g, b = ImageChops.difference(big, Image.new("RGB", big.size, paper)).split()
    diff = ImageChops.lighter(ImageChops.lighter(r, g), b)
    inkimg = diff.point(lambda v: 255 if v > INK_LEVEL else 0).filter(ImageFilter.MaxFilter(3)).resize((w, h), Image.NEAREST)
    ink = bytearray(1 if v and not t else 0 for v, t in zip(inkimg.tobytes(), text_mask))

    # connected pieces of ink, then pieces close to each other (one drawing is many strokes) grouped
    seen = bytearray(w * h)
    label = [-1] * (w * h)                          # which piece each ink pixel belongs to
    pieces = []
    for start in range(w * h):
        if not ink[start] or seen[start]:
            continue
        q, n, members = deque([start]), 0, []
        seen[start] = 1
        x0 = x1 = start % w
        y0 = y1 = start // w
        while q:
            i = q.popleft()
            n += 1
            members.append(i)
            x, y = i % w, i // w
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    xx, yy = x + dx, y + dy
                    if 0 <= xx < w and 0 <= yy < h:
                        j = yy * w + xx
                        if ink[j] and not seen[j]:
                            seen[j] = 1
                            q.append(j)
        if n >= 8 or max(x1 - x0, y1 - y0) >= 3:       # specks of scanner or photocopier noise (a few pt) don't count
            for i in members:
                label[i] = len(pieces)
            pieces.append([x0, y0, x1, y1, n])
    # pieces close to each other belong together (a drawing is many strokes, a dashed box many dashes); a piece that is
    # already a frame of thin lines stays on its own, so a table next to a picture is not swallowed by it
    parent = list(range(len(pieces)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, p in enumerate(pieces):
        if _thin_frame(p):
            continue
        for j in range(i + 1, len(pieces)):
            q = pieces[j]
            if not _thin_frame(q) and p[0] <= q[2] + 2 and p[2] >= q[0] - 2 and p[1] <= q[3] + 2 and p[3] >= q[1] - 2:
                parent[find(i)] = find(j)
    merged = {}
    for i, p in enumerate(pieces):
        g = merged.setdefault(find(i), [p[0], p[1], p[2], p[3], 0])
        g[0], g[1], g[2], g[3], g[4] = min(g[0], p[0]), min(g[1], p[1]), max(g[2], p[2]), max(g[3], p[3]), g[4] + p[4]
    # the scanner's edge (a shadow, the strip a tilted page leaves) is not part of the page
    edge = int(EDGE_BAND * k)
    on_edge = lambda g: g[2] <= edge or g[0] >= w - 1 - edge or g[3] <= edge or g[1] >= h - 1 - edge
    # a sparse frame touching the paper's edge is the scanner's or copier's edge (a dark strip, the corners a straightened
    # page shows), never a table or a frame: those sit inside the margins (a picture to the edge is solid and stays)
    touches = lambda g: g[0] <= 1 or g[1] <= 1 or g[2] >= w - 2 or g[3] >= h - 2
    junk = lambda g: on_edge(g) or (touches(g) and _thin_frame(g))
    groups = [g for g in merged.values() if not junk(g)]
    # pixels of drawings and pictures: what says text sits "on a picture" (lines, frames and the page edge don't count)
    solid_roots = {root for root, g in merged.items() if not junk(g) and not _thin_frame(g) and min(g[2] - g[0], g[3] - g[1]) > 3}
    solid = bytearray(1 if l >= 0 and find(l) in solid_roots else 0 for l in label)
    rect = lambda g: fitz.Rect(g[0] / k, g[1] / k, (g[2] + 1) / k, (g[3] + 1) / k)
    centre = lambda ln: fitz.Point((ln["bbox"][0] + ln["bbox"][2]) / 2, (ln["bbox"][1] + ln["bbox"][3]) / 2)

    out = ScanLayout(lines=[], kept_lines=[])
    for g in groups:
        r = rect(g)
        inside = [ln for ln in lines if r.contains(centre(ln))]
        if _thin_frame(g) and inside:
            (out.tables if len(inside) >= TABLE_MIN_LINES and _grid_like(inside) else out.frames).append(r)
        else:
            out.obstacles.append(r)

    in_known = {}                      # asked again and again below (a test full of tables: 77 s a page), so remembered

    def in_table(ln) -> bool:
        key = tuple(ln["bbox"])
        if key not in in_known:
            in_known[key] = any(t.contains(centre(ln)) for t in out.tables)
        return in_known[key]
    # answer lines: a fill-in template (「＿＿愈＿＿愈＿＿。」: blanks in the text, a line along its foot) was drawn to fit its
    # characters at their own size; written bigger with zhuyin they would no longer sit on it, so it stays as it is
    # (found among the pieces before they were grouped: a blank's line touches specks and strokes it would be grouped with)
    # (thin and long: a copy's blur and the thickening may make a line four pixels high)
    hlines = [rect(g) for g in list(merged.values()) + pieces
              if g[3] - g[1] <= 3 and g[2] - g[0] >= max(6, 4 * (g[3] - g[1] + 1)) and not junk(g)]

    # ink at full layout resolution, before the text was masked out: a line running under the characters
    big_ink = diff.point(lambda v: 1 if v > INK_LEVEL else 0).tobytes()
    bw, bh, bk = big.width, big.height, 2 * LAYOUT_DPI / 72.0

    known = {}                         # template() of a line already looked at: the pairing below asks again and again

    def template(ln) -> bool:
        key = (tuple(ln["bbox"]), ln["char_h"])
        if key not in known:
            known[key] = _template(ln)
        return known[key]

    def _template(ln) -> bool:
        """Characters that sit on an answer line which runs on past them (「＿＿愈＿＿」), unlike a label beside its blank."""
        x0, y0, x1, y1 = ln["bbox"]
        hh = ln["char_h"]
        # a row from just left to just right of the characters, around their foot, nearly all ink (their own strokes never
        # reach outside their box, so this is a line)
        cx0, cx1 = max(0, int((x0 - 0.3 * hh) * bk)), min(bw - 1, int((x1 + 0.3 * hh) * bk))
        rows = range(max(0, int((y1 - 0.15 * hh) * bk)), min(bh - 1, int((y1 + 0.5 * hh) * bk)) + 1)
        under = cx1 > cx0 and any(sum(big_ink[y * bw + x] for x in range(cx0, cx1 + 1)) >= 0.85 * (cx1 - cx0 + 1) for y in rows)
        # (the line's pieces beside the characters end where the widened text area begins: up to about a character away)
        runs_on = any(y0 + 0.3 * hh <= r.y0 <= y1 + 0.6 * hh and r.x1 >= x0 - 1.2 * hh and r.x0 <= x1 + 1.2 * hh
                      and (r.x0 <= x0 - 1.5 * hh or r.x1 >= x1 + 1.5 * hh) for r in hlines)
        return under and runs_on

    # a sentence with a blank to fill in (「藏在＿＿＿＿裡。」) often comes back in two pieces either side of the blank: they
    # become one line again, the blank written as ＿ with it (the line on the scan is covered), so the sentence keeps one size;
    # a label's blank (「姓名：＿＿」) is left to the label (author's report 2026-12-27)
    lines = list(lines)
    while True:
        pair = None
        for a in lines:
            if a["text"][-1:] in "：:" or in_table(a) or template(a):
                continue
            for b in lines:
                if b is a or in_table(b) or template(b) or not _same_row([(None, a["bbox"])], [(None, b["bbox"])]):
                    continue
                hh = max(a["char_h"], b["char_h"])
                gap = b["bbox"][0] - a["bbox"][2]
                if not 1.5 * hh < gap < 20 * hh:
                    continue
                under = next((r for r in hlines if r.x0 >= a["bbox"][2] - 3 and r.x1 <= b["bbox"][0] + 3 and r.width >= 0.6 * gap
                              and a["bbox"][1] + 0.3 * hh <= (r.y0 + r.y1) / 2 <= a["bbox"][3] + 0.6 * hh), None)
                if under is not None:
                    pair = (a, b, under, gap, hh)
                    break
            if pair:
                break
        if not pair:
            break
        a, b, under, gap, hh = pair
        bb = (min(a["bbox"][0], b["bbox"][0]), min(a["bbox"][1], b["bbox"][1]), max(a["bbox"][2], b["bbox"][2]), max(a["bbox"][3], b["bbox"][3]))
        joined = dict(a, text=a["text"] + "＿" * max(2, round(gap / hh)) + b["text"], bbox=bb, chars=a["chars"] + b["chars"],
                      cover=a.get("cover", []) + b.get("cover", []) + [tuple(under + (-1, -2, 1, 2))])
        lines = [joined if l is a else l for l in lines if l is not b]

    # a picture book's page: the picture runs to the page's edges (a worksheet or an article has white margins). Such a
    # page is treated like a picture-book PDF, where the illustration is one big picture: the text is written on it (with
    # the backing where needed) instead of keeping clear of every cloud and tree (author's decision 2026-12-26)
    band = max(2, int(0.04 * min(w, h)))
    border = [i for y in range(h) for x in range(w) if x < band or y < band or x >= w - band or y >= h - band
              for i in (y * w + x,)]
    out.picture_page = bool(border) and sum(solid[i] for i in border) / len(border) >= PICTURE_PAGE_EDGE

    stray_pieces, line_boxes = [], {}

    def hits_other(ln, r) -> bool:
        """r touches a line other than ln (the lines' boxes made once per list of lines, not for every mark looked at)."""
        if line_boxes.get("of") is not lines or line_boxes.get("n") != len(lines):
            line_boxes.update({"of": lines, "n": len(lines), "boxes": [(o, fitz.Rect(o["bbox"])) for o in lines]})
        return any(o is not ln and b.intersects(r) for o, b in line_boxes["boxes"])

    def strays(ln) -> list:
        """Small marks after a line on its row that were not read (a 「）。」 the service missed), one after another: covered with
        the line, so they don't stay on the scan beside the text written back."""
        x0, y0, x1, y1 = ln["bbox"]
        hh = ln["char_h"]
        out_, reach, found = [], x1, True
        # (after an opening bracket the blank inside it comes first: 「一道（」 …… 「）。」; otherwise the marks follow at once)
        # (and when the brackets were read closed up, 「（）」, the real ones lie further right)
        far = 4 * hh if ln["text"][-1:] in OPENING or ln["text"].endswith("\u3000）") else 1.2 * hh
        if not stray_pieces:                           # the pieces as rects, made once (asked for every line, again and again)
            stray_pieces.append([rect(g) for g in pieces if not junk(g)])
        # (only the pieces on the line's row and small enough can ever count: picked once, in the same order)
        row = [r for r in stray_pieces[0]
               if r.y0 >= y0 - 0.5 * hh and r.y1 <= y1 + 0.5 * hh and max(r.width, r.height) <= 1.5 * hh]
        while found:
            found = False
            for r in row:
                if (reach - 1 <= r.x0 <= reach + far and tuple(r + (-1, -1, 1, 1)) not in out_
                        and not hits_other(ln, r)):
                    out_.append(tuple(r + (-1, -1, 1, 1)))
                    reach, found = max(reach, r.x1), True
        if not out_:                                   # dots too small to count as ink (an ellipsis 「……」): the dark marks
            dots = sorted((r for r in dark_marks(fitz.Rect(x1 - 1, y0 - 0.5 * hh, x1 + 4 * hh, y1 + 0.5 * hh), least=3)
                           if max(r.width, r.height) <= 0.5 * hh and r.y0 >= y0 - 0.2 * hh and r.y1 <= y1 + 0.2 * hh
                           and not hits_other(ln, r)), key=lambda r: r.x0)
            reach = x1
            for r in dots:
                if r.x0 > reach + 1.0 * hh:
                    break
                out_.append(tuple(r + (-1, -1, 1, 1)))
                reach = max(reach, r.x1)
        return out_

    paper_grey = sum(paper) / 3
    fine = []                                            # the page at 3x in grey, rendered when first needed

    def dark_marks(area: fitz.Rect, least: int = 4, drop: float = 80, z: float = 2.0) -> list:
        """Dark marks wholly inside `area` (pt), found on their own at 144 dpi: black punctuation on a white cloud of a grey
        sky is part of the cloud's piece of ink, and the dots of an ellipsis are too small to count as ink at all."""
        area = area & page.rect
        if area.is_empty or area.width < 2 or area.height < 2:
            return []
        # (the page is rendered once at 3x and cut from: rendering a clip still runs the whole scan's picture, 30 ms a time)
        if not fine:
            fine.append(page.get_pixmap(matrix=fitz.Matrix(3, 3), colorspace=fitz.csGRAY, alpha=False))
        full = fine[0]
        least = max(2, round(least * (3 / z) ** 2))
        z = 3.0
        x0_, y0_ = max(0, int(area.x0 * z)), max(0, int(area.y0 * z))
        x1_, y1_ = min(full.width, int(area.x1 * z) + 1), min(full.height, int(area.y1 * z) + 1)
        cw, ch = x1_ - x0_, y1_ - y0_
        if cw < 3 or ch < 3:
            return []
        fs, fw = full.samples, full.width
        values = b"".join(fs[y * fw + x0_:y * fw + x1_] for y in range(y0_, y1_))
        area = fitz.Rect(x0_ / z, y0_ / z, x1_ / z, y1_ / z)
        ground = max(paper_grey, sorted(values)[len(values) // 2])    # the paper, or the cloud / bubble the marks sit on
        level = min(ground - drop, 140)
        dark = bytearray(1 if v < level else 0 for v in values)
        marks, seen_ = [], bytearray(cw * ch)
        for start in range(cw * ch):
            if not dark[start] or seen_[start]:
                continue
            q, n = deque([start]), 0
            seen_[start] = 1
            a0 = a1 = start % cw
            b0 = b1 = start // cw
            while q:
                i = q.popleft()
                n += 1
                x, y = i % cw, i // cw
                a0, a1, b0, b1 = min(a0, x), max(a1, x), min(b0, y), max(b1, y)
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        xx, yy = x + dx, y + dy
                        if 0 <= xx < cw and 0 <= yy < ch and dark[yy * cw + xx] and not seen_[yy * cw + xx]:
                            seen_[yy * cw + xx] = 1
                            q.append(yy * cw + xx)
            if n >= least and a0 > 0 and b0 > 0 and a1 < cw - 1 and b1 < ch - 1:     # not part of something running out of the area
                marks.append(fitz.Rect(area.x0 + a0 / z, area.y0 + b0 / z, area.x0 + (a1 + 1) / z, area.y0 + (b1 + 1) / z))
        return marks

    def strays_below(ls) -> list:
        """Punctuation pushed onto a row of its own below a paragraph's last line (「。」」), not read: covered too."""
        last = ls[-1]
        hh = last["char_h"]
        left = min(l["bbox"][0] for l in ls)
        fits = lambda r: (last["bbox"][3] - 0.2 * hh <= r.y0 <= last["bbox"][3] + 1.6 * hh and left - 1 <= r.x0 <= left + 2.5 * hh
                          and max(r.width, r.height) <= 1.5 * hh and not any(fitz.Rect(o["bbox"]).intersects(r) for o in lines))
        found = [rect(g) for g in pieces if not junk(g) and fits(rect(g))]
        if not found:                                  # on a cloud or a coloured patch: the dark marks themselves
            area = fitz.Rect(left - 2, last["bbox"][3] - 0.2 * hh - 1, left + 4 * hh, last["bbox"][3] + 3.2 * hh)
            found = [r for r in dark_marks(area) if fits(r)]
        return sorted(tuple(r + (-1, -1, 1, 1)) for r in found)

    # a slash between two readings the service skipped (「（ㄓㄠˊ　ㄓㄜ）」 for 「（ㄓㄠˊ／ㄓㄜ）」): covered with the line, it would be
    # lost; a tall thin mark in the gap between the two zhuyin groups puts it back
    for ln in lines:
        gaps = [(a[1], b[1]) for a, b in zip(ln["chars"], ln["chars"][1:]) if a[1] and b[1] and BOPOMOFO.match(a[0])
                and BOPOMOFO.match(b[0]) and b[1][0] - a[1][2] > 1.5 * ln["char_h"]]
        runs = list(re.finditer(r"(?<=[ㄅ-ㄩˊˇˋ˙])\u3000+(?=[ㄅ-ㄩ˙])", ln["text"]))
        if not gaps or len(gaps) != len(runs):
            continue
        hh, text = ln["char_h"], ln["text"]
        for (a, b), m in reversed(list(zip(gaps, runs))):
            area = fitz.Rect(a[2] + 0.5, min(a[1], b[1]) - 0.2 * hh, b[0] - 0.5, max(a[3], b[3]) + 0.2 * hh)
            if any(r.height >= 0.5 * hh and r.width <= 0.7 * hh for r in dark_marks(area, least=3, drop=40)):
                text = text[:m.start()] + "\u3000／\u3000" + text[m.end():]
        ln["text"] = text

    # a full stop after a heading that is not on the scan (a copier's speck read as 「。」, which the service does now and
    # then): a real 。 is a ring about a third of a character high. Only headings are checked (one short line of its own,
    # set larger than the text, no other punctuation): a sentence's full stop is left alone
    usual_h = median([l["char_h"] for l in lines]) if lines else 0
    one_line = Counter((l["block"], l["para"]) for l in lines)
    for ln in lines:
        if not ln["text"].endswith("。") or not ln["chars"] or ln["chars"][-1][0] != "。" or not ln["chars"][-1][1]:
            continue
        if (one_line[(ln["block"], ln["para"])] != 1 or len(ln["text"]) > 16 or ln["char_h"] < 1.1 * usual_h
                or any(c in PUNCT for c in ln["text"][:-1])):
            continue
        hh, box = ln["char_h"], fitz.Rect(ln["chars"][-1][1])
        area = fitz.Rect(box.x0 - 0.3 * hh, box.y0 - 0.3 * hh, box.x1 + 1.0 * hh, box.y1 + 0.5 * hh)   # (its box is often narrow)
        # (a thin, light ring comes apart into bits: they are taken together)
        bits = [r for r in dark_marks(area, least=2, drop=40, z=3.0) if r.x0 >= box.x0 - 0.15 * hh]
        whole = fitz.Rect(min(r.x0 for r in bits), min(r.y0 for r in bits), max(r.x1 for r in bits), max(r.y1 for r in bits)) if bits else None
        if whole is None or max(whole.width, whole.height) < 0.22 * hh:
            ln["text"] = ln["text"][:-1]

    paras = {}
    for ln in lines:
        paras.setdefault((ln["block"], ln["para"]), []).append(ln)
    for key, ls in paras.items():
        bb = fitz.Rect(min(l["bbox"][0] for l in ls), min(l["bbox"][1] for l in ls), max(l["bbox"][2] for l in ls), max(l["bbox"][3] for l in ls))
        m = 0.3 * max(l["char_h"] for l in ls) + 5            # beyond the text's own (widened) area
        x0, y0, x1, y1 = cell((bb.x0 - m, bb.y0 - m, bb.x1 + m, bb.y1 + m))
        # the text can be covered and written back when what lies right around it is one even colour (white paper, a plain
        # sky, the inside of a speech bubble, a dark band: there the new text always gets the white backing); on a busy
        # picture it stays as it is
        # busy = the colour keeps changing from pixel to pixel (a detailed picture, a photo); a plain sky with a cloud, or a
        # bubble's outline, changes only along an edge
        # (lines and frames don't count: a dashed box changes colour at every dash)
        cells = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
                 if not text_mask[y * w + x] and not (ink[y * w + x] and not solid[y * w + x])]
        inside = set(cells)
        steps = edges = 0
        for x, y in cells:
            for nx, ny in ((x + 1, y), (x, y + 1)):
                if (nx, ny) in inside:
                    a, c2 = px(x, y), px(nx, ny)
                    steps += 1
                    edges += max(abs(a[0] - c2[0]), abs(a[1] - c2[1]), abs(a[2] - c2[2])) > INK_LEVEL
        busy = steps > 0 and edges / steps > BUSY_SHARE
        zy = has_zhuyin(ls) or zhuyin_between(page, ls, fine)
        # on a picture book's page a short string with no Chinese characters (「88」 read off two little figures) is part of
        # the picture: it is left alone (not covered, not rewritten, not counted)
        if out.picture_page and not any(HAN.match(c) for l in ls for c in l["text"]) and sum(len(l["text"].strip()) for l in ls) <= 4:
            continue
        out.templates += [l for l in ls if not in_table(l) and template(l)]
        if busy or zy or any(in_table(l) or template(l) for l in ls):
            out.kept_lines += ls
            if not any(in_table(l) or template(l) for l in ls):   # text in a table is counted with the table; a template is no puzzle
                out.kept_regions += 1
            continue
        # (only for a paragraph left open: a closing quote had to be added, or it ends on a character; one that ends on
        # punctuation, 「（　　　）」, has its marks to the right)
        open_end = bool(ls[-1].get("reach")) or bool(HAN.match(ls[-1]["text"][-1:]))
        right_marks = [strays(l) for l in ls]          # (looked for first: marks right after the text are what was missed)
        below = strays_below(ls) if open_end and not right_marks[-1] else []
        if below:
            last = ls[-1]
            last["cover"] = last.get("cover", []) + below
            dot = any(max(r[2] - r[0], r[3] - r[1]) <= 0.6 * last["char_h"] + 2 for r in below)    # a 。 among them
            body = last["text"].rstrip("」』")
            if dot and body[-1:] not in "。！？…":                 # its full stop (before any closing quote)
                last["text"] = body + "。" + last["text"][len(body):]
        for l, marks in zip(ls, right_marks):
            out.paper[len(out.lines)] = _paper_around(l, cell, px, text_mask, ink, w, paper)
            l["cover"] = l.get("cover", []) + marks
            # an ellipsis read as a single dot (「啦.」 for 「啦……」): the dots after it say so
            tiny = [m for m in marks if max(m[2] - m[0], m[3] - m[1]) <= 0.5 * l["char_h"] + 2]
            if re.search(r"[.．‧·…]+$", l["text"]) and len(tiny) >= 2:
                l["text"] = re.sub(r"[.．‧·…]+$", "……", l["text"])
            # the last of them a small dot, and the sentence has no end: it was the full stop
            if marks and l["text"][-1:] not in "。！？…" and max(marks[-1][2] - marks[-1][0], marks[-1][3] - marks[-1][1]) <= 0.8 * l["char_h"] + 2:
                l["text"] += "。"
            out.lines.append(l)
    # what is kept stays on the scan as ink: the rewritten text must keep clear of it like of a picture
    for ls in _by_para(out.kept_lines):
        if not any(t.contains(centre(ls[0])) for t in out.tables):
            out.obstacles.append(fitz.Rect(min(l["bbox"][0] for l in ls), min(l["bbox"][1] for l in ls),
                                           max(l["bbox"][2] for l in ls), max(l["bbox"][3] for l in ls)))
    grey = big.convert("L")
    faint = ImageChops.subtract(grey.filter(ImageFilter.MaxFilter(9)), grey).point(lambda v: 1 if v >= 5 else 0).tobytes()
    # the cells of each table, from its ruled lines (rows / columns that are nearly all ink across the table), and its text
    for t in out.tables:
        cells = _grid_cells(t, faint, bw, bh, bk)
        if cells:
            out.table_cells.append((t, cells))
    for ln in lines:
        if in_table(ln):
            out.table_lines.append((ln, _paper_around(ln, cell, px, text_mask, ink, w, paper)))
    # cells with print in them but no text read: the service often misses a character standing alone (a 生字 column)
    for _t, cells in out.table_cells:
        for c in cells:
            if any(c.contains(centre(ln)) for ln in lines):
                continue
            x0, y0, x1, y1 = cell((c.x0 + 4, c.y0 + 4, c.x1 - 4, c.y1 - 4))
            if x1 <= x0 or y1 <= y0:
                continue
            # strokes: clearly darker than the cell's own paper (yellowed or unevenly lit paper is no print)
            greys = [sum(px(x, y)) / 3 for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
            ground = sorted(greys)[len(greys) // 2]
            if sum(1 for g in greys if g < ground - 70) >= 4:
                out.unread_cells.append(c)
    return out


def _grid_cells(rect, faint: bytes, bw, bh, bk) -> list:
    """The cells of a ruled table on a scan: its lines are rows and columns of the table that are a little darker than what
    lies just around them (hairlines of 0.1 pt are only a shade darker than the paper) nearly all the way across (a row or
    column either side counts too: a line may be a little off straight); a row of text has gaps between its characters."""
    x0, x1 = max(0, int(rect.x0 * bk)), min(bw - 1, int(rect.x1 * bk))
    y0, y1 = max(0, int(rect.y0 * bk)), min(bh - 1, int(rect.y1 * bk))
    if x1 - x0 < 10 or y1 - y0 < 10:
        return []
    at = lambda x, y: 0 <= x < bw and 0 <= y < bh and faint[y * bw + x]

    def ruled(positions, along, inked):
        hits = []
        for p in positions:
            n = sum(1 for q in along if inked(p - 1, q) or inked(p, q) or inked(p + 1, q))
            if n >= 0.8 * len(along):
                hits.append(p)
        groups = []
        for p in hits:                                   # a line a few pixels thick is one line
            if groups and p - groups[-1][-1] <= 2:
                groups[-1].append(p)
            else:
                groups.append([p])
        return [sum(g) / len(g) for g in groups]
    rows = ruled(range(y0, y1 + 1), range(x0, x1 + 1), lambda y, x: at(x, y))
    cols = ruled(range(x0, x1 + 1), range(y0, y1 + 1), lambda x, y: at(x, y))
    if len(rows) < 2 or len(cols) < 2:
        return []
    return [fitz.Rect(cols[i] / bk, rows[j] / bk, cols[i + 1] / bk, rows[j + 1] / bk)
            for j in range(len(rows) - 1) for i in range(len(cols) - 1)]


def _paper_around(ln, cell, px, text_mask, ink, w, paper) -> tuple:
    """The colour of the paper right around a line (the median of what is neither text nor ink), 0-1 RGB."""
    x0, y0, x1, y1 = cell((ln["bbox"][0] - 4, ln["bbox"][1] - 4, ln["bbox"][2] + 4, ln["bbox"][3] + 4))
    ring = [px(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)
            if not text_mask[y * w + x] and not ink[y * w + x]]
    if len(ring) < 4:
        return tuple(v / 255 for v in paper)
    return tuple(sorted(c[i] for c in ring)[len(ring) // 2] / 255 for i in range(3))


def _by_para(lines):
    paras = {}
    for ln in lines:
        paras.setdefault((ln["block"], ln["para"]), []).append(ln)
    return list(paras.values())


def _thin_frame(g) -> bool:
    gw, gh = g[2] - g[0] + 1, g[3] - g[1] + 1
    return gw >= 12 and gh >= 8 and g[4] / (gw * gh) < TABLE_DENSITY


def _grid_like(lines) -> bool:
    """Text in a table sits in rows and columns: at least two different rows and two different columns."""
    xs = sorted(round(l["bbox"][0] / 20) for l in lines)
    ys = sorted(round(l["bbox"][1] / 10) for l in lines)
    return len(set(xs)) >= 2 and len(set(ys)) >= 2


# ---------------- the work for one conversion ----------------

def recognise_pages(doc, page_numbers: List[int], client, lookup: Callable[[str], Optional[dict]],
                    store: Callable[[str, dict], None], budget: int, progress: Callable = None) -> dict:
    """Recognise the given pages (1-based) of the open document. A page already recognised (lookup by the hash of its
    picture) costs nothing; at most `budget` pages are sent to the service.
    Returns {"lines": {page: [line, ...]}, "angles": {page: tilt}, "turns": {page: quarter turn clockwise}, "sent": n,
    "over_budget": [pages], "failed": [pages]}; the lines of a page with a turn lie on the page turned (turn_pages)."""
    tick = progress or (lambda *a: None)
    pictures = {}
    for no in page_numbers:
        pictures[no] = page_picture(doc[no - 1])
    result = {"lines": {}, "angles": {}, "turns": {}, "sent": 0, "over_budget": [], "failed": []}
    todo = []
    for no in page_numbers:
        key = picture_key(pictures[no])
        hit = lookup(key)
        if hit is not None:
            result["lines"][no] = hit["lines"]
            result["angles"][no] = hit.get("angle", 0.0)
            result["turns"][no] = hit.get("turn", 0)
        elif len(todo) < budget:
            todo.append((no, key))
        else:
            result["over_budget"].append(no)

    def annotate(picture):                     # one more try when the service is slow or the network hiccups
        try:
            return client.annotate(picture)
        except Exception:
            return client.annotate(picture)

    def one(item):
        no, key = item
        try:
            resp = annotate(pictures[no])
            turn = text_turn(resp)
            resp = turn_response(resp, turn)
            angle = skew_angle(resp)
            angle = angle if SKEW_MIN <= abs(angle) <= SKEW_MAX else 0.0
            return no, key, {"lines": lines_from_vision(resp, angle=angle), "angle": angle, "turn": turn}
        except Exception:
            return no, key, None
    done = 0
    if todo:
        tick("ocr", 0, len(todo))
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        for no, key, got in pool.map(one, todo):
            result["sent"] += 1
            done += 1
            tick("ocr", done, len(todo))
            if got is None:
                result["failed"].append(no)
                continue
            result["lines"][no], result["angles"][no], result["turns"][no] = got["lines"], got["angle"], got["turn"]
            store(key, got)
    return result


REREAD_DPI = 300


def reread_cells(page, cells: List[fitz.Rect], client, lookup, store) -> tuple:
    """Read the given cells once more: cut out (with a margin), stacked into one picture, sent in a single request (a
    character alone in a cell is easier to read on its own). Returns (lines in page coordinates, requests sent)."""
    from PIL import Image
    k = REREAD_DPI / 72.0
    pix = page.get_pixmap(dpi=REREAD_DPI, colorspace=fitz.csGRAY, alpha=False)
    im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    crops, y = [], 30
    for c in cells:
        r = (c + (2, 2, -2, -2))
        box = (max(0, int(r.x0 * k)), max(0, int(r.y0 * k)), min(im.width, int(r.x1 * k)), min(im.height, int(r.y1 * k)))
        if box[2] - box[0] < 8 or box[3] - box[1] < 8:
            continue
        crops.append((c, box, y))
        y += box[3] - box[1] + 60
    if not crops:
        return [], 0
    width = max(b[2] - b[0] for _c, b, _y in crops) + 60
    mosaic = Image.new("L", (width, y), 255)
    for _c, b, top in crops:
        mosaic.paste(im.crop(b), (30, top))
    buf = io.BytesIO()
    mosaic.save(buf, "JPEG", quality=90)
    data = buf.getvalue()
    key = picture_key(data)
    hit, sent = lookup(key), 0
    if hit is None:
        try:
            hit = {"lines": lines_from_vision(client.annotate(data), dpi=REREAD_DPI)}
        except Exception:
            return [], 1
        sent = 1
        store(key, hit)
    out = []
    for n, ln in enumerate(hit["lines"]):
        cy = (ln["bbox"][1] + ln["bbox"][3]) / 2 * k            # in mosaic pixels
        owner = next(((c, b, top) for c, b, top in crops if top - 20 <= cy <= top + (b[3] - b[1]) + 20), None)
        if owner is None:
            continue
        c, b, top = owner
        dx, dy = b[0] / k - 30 / k, b[1] / k - top / k          # mosaic pt -> page pt
        move = lambda bb: (bb[0] + dx, bb[1] + dy, bb[2] + dx, bb[3] + dy) if bb else bb
        out.append(dict(ln, bbox=move(ln["bbox"]), chars=[(ch, move(bb)) for ch, bb in ln["chars"]], block=9000 + n, para=0))
    return out, sent


MAX_SCAN_SIDE = 1191.0      # a scanned page longer than A3 (pt) is a photo made into a PDF at one pt per pixel ...
FIT_SIDE = 842.0            # ... and is scaled down to A4's length (its picture is kept as it is, nothing is lost)


def oversized(page) -> bool:
    return max(page.rect.width, page.rect.height) > MAX_SCAN_SIDE


def fit_pages(in_path: str, out_path: str, page_numbers: List[int]) -> None:
    """A copy of the PDF with the given pages scaled down to A4's length, keeping their shape. A phone's photo made into a
    PDF is a page of 3024 x 4032 pt (one pt per pixel): at the recognition resolution its picture is far too big for the
    service, and the text written back at 18 pt would be tiny on a page over a metre tall."""
    with fitz.open(in_path) as src, fitz.open(in_path) as doc:
        for no in page_numbers:
            rect = src[no - 1].rect
            k = FIT_SIDE / max(rect.width, rect.height)
            new = doc.new_page(pno=no - 1, width=rect.width * k, height=rect.height * k)
            new.show_pdf_page(new.rect, src, no - 1)
            doc.delete_page(no)
        doc.save(out_path, garbage=3, deflate=True)


def straighten_pages(in_path: str, out_path: str, angles: Dict[int, float]) -> None:
    """A copy of the PDF with the tilted scanned pages turned straight (rendered at OCR_DPI and rotated; the corners that
    come into view are filled with the colour of the scan's edge)."""
    from PIL import Image
    with fitz.open(in_path) as doc:
        for no, angle in angles.items():
            if not angle:
                continue
            page = doc[no - 1]
            rect = page.rect
            pix = page.get_pixmap(dpi=OCR_DPI, alpha=False)
            im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            edge = [im.getpixel((x, y)) for x in range(0, im.width, 7) for y in (2, im.height - 3)]
            fill = tuple(sorted(c[i] for c in edge)[len(edge) // 2] for i in range(3))
            im = im.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=fill)
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88)
            new = doc.new_page(pno=no - 1, width=rect.width, height=rect.height)
            new.insert_image(new.rect, stream=buf.getvalue())
            doc.delete_page(no)
        doc.save(out_path, garbage=3, deflate=True)
