"""Scanned pages: the recognition answer turned into lines, the scan's tables and pictures, both layouts, and the API
(monthly budget, cache, errors). Cloud Vision is never called: a fake answers with the text layer of the page the scan was
made from (a perfect recognition), so the tests check our side of the work."""
import io
import os
import re
import tempfile

import fitz
import pytest

import tests.test_api as t
import zhuyin.scan_ocr as so
from app.config import Settings
from app.limits import InMemoryMonthlyBudget
from app.main import create_app
from fastapi.testclient import TestClient
from zhuyin.pipeline import convert_pdf

SENT = "小熊撐著一把又大又紅的雨傘，慢慢地走回家。"
BOPOMOFO = "ㄅㄆㄇㄈㄉㄊㄋㄌㄍㄎㄏㄐㄑㄒㄓㄔㄕㄖㄗㄘㄙㄧㄨㄩㄚㄛㄜㄝㄞㄟㄠㄡㄢㄣㄤㄥㄦ"
han = lambda text: "".join(re.findall(r"[\u4e00-\u9fff]", text))      # the characters, without the zhuyin between them


def _source(lines=(SENT,), table=False, picture=False) -> fitz.Document:
    """A text page (A4) to make a scan of: lines of text, optionally a bordered table with text and a solid picture."""
    doc = fitz.open()
    p = doc.new_page()
    y = 90
    for text in lines:
        p.insert_text((60, y), text, fontname="china-t", fontsize=14)
        y += 50                                                   # separate paragraphs (more than two lines apart)
    if table:
        for i in range(4):
            p.draw_line((60, 400 + 30 * i), (420, 400 + 30 * i), width=0.8)
        for x in (60, 180, 300, 420):
            p.draw_line((x, 400), (x, 490), width=0.8)
        for i, word in enumerate(("春天", "夏天")):
            p.insert_text((70, 420 + 30 * i), word, fontname="china-t", fontsize=12)
            p.insert_text((190, 420 + 30 * i), "溫暖", fontname="china-t", fontsize=12)
    if picture:
        p.draw_rect(fitz.Rect(300, 600, 520, 760), color=None, fill=(0.2, 0.4, 0.7))
    return doc


def _scan_of(src: fitz.Document, tilt: float = 0.0) -> fitz.Document:
    """The same pages as pictures only (no text layer), as a scanner would make them; tilt: degrees clockwise."""
    from PIL import Image
    out = fitz.open()
    for page in src:
        pix = page.get_pixmap(dpi=200)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        if tilt:
            im = im.rotate(-tilt, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        p = out.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, stream=buf.getvalue())
    return out


def _vision_answer(page, tilt: float = 0.0) -> dict:
    """What a perfect Cloud Vision would answer for a picture of this page at OCR_DPI: one paragraph per text line
    (tilt: the page was scanned turned this many degrees clockwise)."""
    import math
    k = so.OCR_DPI / 72.0
    W, H = page.rect.width * k, page.rect.height * k
    c, s_ = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
    turn = lambda x, y: (int(W / 2 + (x - W / 2) * c - (y - H / 2) * s_), int(H / 2 + (x - W / 2) * s_ + (y - H / 2) * c))
    vertex = lambda x, y: dict(zip("xy", turn(x * k, y * k)))
    paras = []
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            syms = [c for s in l["spans"] for c in s["chars"] if c["c"].strip()]
            if not syms:
                continue
            symbols = [{"text": ch["c"], "boundingBox": {"vertices": [
                vertex(ch["bbox"][0], ch["bbox"][1]), vertex(ch["bbox"][2], ch["bbox"][1]),
                vertex(ch["bbox"][2], ch["bbox"][3]), vertex(ch["bbox"][0], ch["bbox"][3])]}} for ch in syms]
            symbols[-1]["property"] = {"detectedBreak": {"type": "LINE_BREAK"}}
            paras.append({"words": [{"symbols": symbols}]})
    return {"fullTextAnnotation": {"pages": [{"width": int(W), "height": int(H),
                                              "blocks": [{"blockType": "TEXT", "paragraphs": [p]} for p in paras]}], "text": ""}}


class FakeVision:
    """Answers from the text pages the scans were made from; counts its calls in a file (the work runs in a child process)."""

    def __init__(self, sources, log):
        self.answers = {}
        for src in sources:
            scan = _scan_of(src)
            for sp, page in zip(scan, src):
                self.answers[so.picture_key(so.page_picture(sp))] = _vision_answer(page)
        self.log = log

    def annotate(self, picture):
        with open(self.log, "a") as f:
            f.write("call\n")
        return self.answers[so.picture_key(picture)]


def _lines_for(src):
    return {i + 1: so.lines_from_vision(_vision_answer(p)) for i, p in enumerate(src)}


# ---------------- reading the answer ----------------

def _answer(rows):
    """rows: [(text, x0, y0, char width)] -> a Vision answer at OCR_DPI with one paragraph holding all rows (row by row)."""
    k = so.OCR_DPI / 72.0
    symbols = []
    for text, x0, y0, w in rows:
        for i, c in enumerate(text):
            x = x0 + i * w
            symbols.append({"text": c, "boundingBox": {"vertices": [{"x": int(x * k), "y": int(y0 * k)}, {"x": int((x + w * 0.9) * k), "y": int(y0 * k)},
                                                                    {"x": int((x + w * 0.9) * k), "y": int((y0 + 14) * k)}, {"x": int(x * k), "y": int((y0 + 14) * k)}]}})
        symbols[-1]["property"] = {"detectedBreak": {"type": "LINE_BREAK"}}
    return {"fullTextAnnotation": {"pages": [{"blocks": [{"blockType": "TEXT", "paragraphs": [{"words": [{"symbols": symbols}]}]}]}]}}


def test_blank_between_brackets_comes_back_as_spaces_and_punctuation_turns_fullwidth():
    lines = so.lines_from_vision(_answer([("一道,彩虹(", 60, 100, 15), (")。", 60 + 7 * 15 + 60, 100, 15)]))
    assert len(lines) == 1 and re.fullmatch("一道，彩虹（　{4,6}）。", lines[0]["text"]), lines


def test_side_by_side_rows_stay_apart_but_times_keep_their_colon():
    lines = so.lines_from_vision(_answer([("左邊的字", 60, 100, 15), ("右邊的字", 330, 100, 15), ("早上7:30集合", 60, 130, 15)]))
    assert [l["text"] for l in lines] == ["左邊的字", "右邊的字", "早上7:30集合"]


def test_list_items_are_paragraphs_of_their_own():
    lines = so.lines_from_vision(_answer([("1.第一題要寫", 60, 100, 15), ("2.第二題要寫", 60, 130, 15)]))
    assert len(so.text_dict(lines)["blocks"]) == 2


# ---------------- the scan ----------------

def test_scan_analysis_finds_the_table_and_the_picture():
    src = _source(lines=(SENT,), table=True, picture=True)
    scan = _scan_of(src)
    layout = so.analyse_scan(scan[0], _lines_for(src)[1])
    assert len(layout.tables) == 1
    assert any(r.contains(fitz.Point(400, 680)) for r in layout.obstacles)                  # the picture
    assert {l["text"] for l in layout.kept_lines} >= {"春天", "夏天"}                         # table text stays as it is
    assert [l["text"] for l in layout.lines] == [SENT]


def test_needs_ocr_only_for_pages_without_text():
    src = _source()
    assert not so.needs_ocr(src[0])
    assert so.needs_ocr(_scan_of(src)[0])


def _convert(doc, scans, mode):
    d = tempfile.mkdtemp()
    path, out = os.path.join(d, "in.pdf"), os.path.join(d, "out.pdf")
    doc.save(path)
    r = convert_pdf(path, out, mode=mode, scans=scans)
    return r, fitz.open(out)


def test_keep_page_writes_the_scanned_text_back_with_zhuyin():
    src = _source(lines=(SENT, "大家一起走回家。"), table=True)
    r, out = _convert(_scan_of(src), _lines_for(src), "keep")
    text = "".join(p.get_text() for p in out)
    assert "小熊撐著" in han(text) and any(c in text for c in BOPOMOFO)
    assert "春天" in han(text)                                           # the table's cells get zhuyin too
    assert r["notes"]["scanned_pages"] == [1] and r["notes"]["tables_kept_as_image"] == 0
    # the old text is covered with the paper colour: the rewritten text is the only dark ink where it stood
    sample = out[0].get_pixmap(dpi=36, colorspace=fitz.csGRAY)
    assert sample.pixel(int(500 * 0.5), int(86 * 0.5))[0] > 200     # right of the new text, where the old line ran (white now)


def test_text_only_layout_uses_the_scanned_text():
    src = _source(lines=(SENT,))
    r, out = _convert(_scan_of(src), _lines_for(src), "text")
    assert "小熊撐著" in han(out[0].get_text()) and r["notes"]["scanned_pages"] == [1]
    assert not out[0].get_images()


# ---------------- the API ----------------

class ScanApi(t.ApiTest):
    monthly = 50

    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.tmp.name, "vision_calls")
        self.srcs = [_source(lines=(SENT,)), _source(lines=("大家一起走回家。",))]
        fake = FakeVision(self.srcs, self.log)
        orig = so.VisionClient.annotate
        so.VisionClient.annotate = lambda _self, picture: fake.annotate(picture)
        self.addCleanup(setattr, so.VisionClient, "annotate", orig)
        self.settings = Settings(storage_dir=os.path.join(self.tmp.name, "results"), mp_start="fork", daily_limit_per_ip=5,
                                 daily_limit_global=0, ocr_backend="vision", ocr_monthly_pages=self.monthly)
        self.client = TestClient(create_app(self.settings))

    def scanned(self, i=0):
        return _scan_of(self.srcs[i]).tobytes()

    def calls(self):
        return open(self.log).read().count("call") if os.path.exists(self.log) else 0


class TestScanApi(ScanApi):
    def test_scanned_file_is_converted(self):
        r = self.client.post("/api/convert", content=self.scanned(), headers=t.PDF)
        assert r.status_code == 200, r.text
        assert r.json()["notes"]["scanned_pages"] == [1]

    def test_preview_then_convert_sends_the_page_once(self):
        for q in ("font_pt=18", "font_pt=24"):
            r = self.client.post("/api/preview?" + q, content=self.scanned(), headers=t.PDF)
            assert r.status_code == 200 and r.headers.get("x-scanned") == "1", r.text
        assert self.client.post("/api/convert", content=self.scanned(), headers=t.PDF).status_code == 200
        assert self.calls() == 1

    def test_picture_on_top_layout_asks_for_another_layout(self):
        r = self.client.post("/api/convert?mode=reflow", content=self.scanned(), headers=t.PDF)
        assert r.status_code == 422 and self.error_code(r) == "scan_needs_keep"
        assert self.calls() == 0

    def test_recognition_failure_is_reported_and_the_daily_quota_given_back(self):
        so.VisionClient.annotate = lambda _self, picture: (_ for _ in ()).throw(RuntimeError("down"))
        for _ in range(6):                                  # more than the daily limit of 5: refunded each time
            r = self.client.post("/api/convert", content=self.scanned(), headers=t.PDF)
            assert r.status_code == 503 and self.error_code(r) == "ocr_failed", r.text


class TestScanBudget(ScanApi):
    monthly = 1

    def test_month_used_up(self):
        assert self.client.post("/api/convert", content=self.scanned(0), headers=t.PDF).status_code == 200
        r = self.client.post("/api/convert", content=self.scanned(1), headers=t.PDF)
        assert r.status_code == 429 and self.error_code(r) == "ocr_quota"
        assert self.calls() == 1


def test_monthly_budget_grants_what_is_left():
    b = InMemoryMonthlyBudget(5)
    assert b.take(3) == 3 and b.take(3) == 2 and b.take(1) == 0
    b.give_back(2)
    assert b.take(4) == 2


def test_production_refuses_the_development_token_command(monkeypatch):
    for k, v in {"ZHUYIN_ENV": "production", "ZHUYIN_OCR": "vision", "ZHUYIN_OCR_TOKEN_CMD": "gcloud auth print-access-token"}.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(RuntimeError, match="ZHUYIN_OCR_TOKEN_CMD"):
        Settings().check_production()


def test_a_tilted_scan_is_measured_and_straightened():
    src = _source(lines=(SENT, "大家一起走回家，一路上說說笑笑。"))
    scan = _scan_of(src, tilt=1.5)
    resp = _vision_answer(src[0], tilt=1.5)
    angle = so.skew_angle(resp)
    assert abs(angle - 1.5) < 0.2
    lines = so.lines_from_vision(resp, angle=angle)
    d = tempfile.mkdtemp()
    scan.save(os.path.join(d, "in.pdf"))
    so.straighten_pages(os.path.join(d, "in.pdf"), os.path.join(d, "straight.pdf"), {1: angle})
    page = fitz.open(os.path.join(d, "straight.pdf"))[0]
    for ln in lines:                                   # each line's box sits on its text on the straightened page, and is flat
        box = fitz.Rect(ln["bbox"])
        assert box.height < 20
        pix = page.get_pixmap(dpi=72, clip=box, colorspace=fitz.csGRAY)
        assert min(pix.samples) < 100


def test_a_sideways_scan_is_turned_upright(tmp_path):
    """A scan lying on its side (no /Rotate to say so; 2026-12-31): which way the text runs is read from the service's
    answer, the page is turned upright and the boxes with it."""
    from PIL import Image
    src = _source(lines=(SENT, "大家一起走回家，一路上說說笑笑。"))
    pix = src[0].get_pixmap(dpi=200)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).rotate(90, expand=True)   # a quarter anticlockwise
    buf = io.BytesIO()
    im.save(buf, "PNG")
    scan = fitz.open()
    scan.new_page(width=src[0].rect.height, height=src[0].rect.width).insert_image(fitz.Rect(0, 0, src[0].rect.height, src[0].rect.width), stream=buf.getvalue())
    scan.save(tmp_path / "in.pdf")
    upright = _vision_answer(src[0])
    sideways = so.turn_response(upright, 270)          # the same answer for the picture lying on its side
    assert so.text_turn(upright) == 0 and so.text_turn(sideways) == 90
    back = so.turn_response(sideways, 90)
    assert back["fullTextAnnotation"]["pages"][0]["width"] == upright["fullTextAnnotation"]["pages"][0]["width"]
    so.turn_pages(str(tmp_path / "in.pdf"), str(tmp_path / "up.pdf"), {1: 90})
    page = fitz.open(tmp_path / "up.pdf")[0]
    assert page.rotation == 0 and page.rect.width < page.rect.height
    lines = so.lines_from_vision(back)
    assert han("".join(ln["text"] for ln in lines)) == han(SENT + "大家一起走回家，一路上說說笑笑。")
    for ln in lines:                                   # each line's box sits on its text on the page turned upright
        box = fitz.Rect(ln["bbox"])
        assert box.width > box.height
        assert min(page.get_pixmap(dpi=72, clip=box, colorspace=fitz.csGRAY).samples) < 100


def test_a_page_with_little_text_is_not_turned():
    few = so.turn_response(_answer([("大家好", 60, 90, 14)]), 270)
    assert so.text_turn(few) == 0


def test_fill_in_template_stays_but_labels_get_zhuyin():
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((60, 100), "例：雨愈下愈大。", fontname="china-t", fontsize=14)
    p.draw_line((60, 164), (330, 164), width=1)                # 「＿＿愈＿＿＿愈＿＿」: the characters sit on the line
    for x in (120, 230):
        p.insert_text((x, 160), "愈", fontname="china-t", fontsize=14)
    p.insert_text((60, 220), "姓名：", fontname="china-t", fontsize=14)
    p.draw_line((105, 224), (220, 224), width=1)               # the blank after a label
    layout = so.analyse_scan(_scan_of(doc)[0], _lines_for(doc)[1])
    assert sorted(l["text"] for l in layout.kept_lines) == ["愈", "愈"]
    assert {"例：雨愈下愈大。", "姓名："} <= {l["text"] for l in layout.lines}


def test_widely_spaced_lines_of_one_paragraph_come_back_together():
    long = "小熊撐著一把又大又紅的雨傘，慢慢地走回家，一路上看見好多" * 1
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((60, 100), long, fontname="china-t", fontsize=14)
    p.insert_text((60, 140), "朋友。", fontname="china-t", fontsize=14)      # the paragraph's last line, double spaced
    blocks = so.text_dict(_lines_for(doc)[1])["blocks"]
    assert len(blocks) == 1 and len(blocks[0]["lines"]) == 2


def test_specks_read_as_tone_marks_are_dropped_and_real_zhuyin_is_recognised():
    assert so._ocr_noise("˙化碳變成") == "化碳變成"                     # a speck the service read as the neutral-tone dot
    assert so._ocr_noise("這是ㄧ本書") == "這是一本書"                    # ㄧ alone among characters is 一
    assert so._ocr_noise("（ㄓㄤˇ／ㄔㄤˊ）") == "（ㄓㄤˇ／ㄔㄤˊ）"
    assert not so.has_zhuyin([{"text": "化碳變成"}])
    assert not so.has_zhuyin([{"text": "小熊長（ㄓㄤˇ／ㄔㄤˊ）"}])            # zhuyin as content: written back
    assert not so.has_zhuyin([{"text": "注音符號練習：ㄅㄆㄇㄈ、ㄉㄊㄋㄌ"}])
    assert so.has_zhuyin([{"text": "小ㄒㄧㄠˇ熊ㄒㄩㄥˊ撐ㄔㄥ著˙ㄓㄜ傘ㄙㄢˇ"}])     # a textbook line with zhuyin beside each character


def test_text_on_a_dark_band_is_written_back_on_a_white_backing():
    doc = fitz.open()
    p = doc.new_page()
    p.draw_rect(fitz.Rect(0, 600, 595, 760), color=None, fill=(0.15, 0.18, 0.3))
    p.insert_text((60, 680), SENT, fontname="china-t", fontsize=14, color=(1, 1, 1))
    lines = _lines_for(doc)
    r, out = _convert(_scan_of(doc), lines, "keep")
    assert "小熊撐著" in han(out[0].get_text())
    assert any(d.get("fill") and min(d["fill"]) > 0.95 for d in out[0].get_drawings())      # the backing


def test_a_lone_dash_before_a_heading_is_one():
    lines = so.lines_from_vision(_answer([("-", 60, 100, 9), ("生字練習", 85, 100, 15)]))
    assert [l["text"] for l in lines] == ["一、生字練習"]
    assert so._ocr_noise("第-次") == "第一次" and so._ocr_noise("1-3頁") == "1-3頁"


def test_a_heading_number_read_alone_takes_the_headings_size():
    ln = lambda t, x0, y0, x1, y1, h: {"text": t, "bbox": (x0, y0, x1, y1), "char_h": h, "block": 0, "para": 0, "chars": []}
    lines = so._short_heads([ln("四、", 52, 53, 71, 60, 6.4), ln("閱讀測驗", 78, 50, 130, 62, 11.9),
                             ln("小", 300, 53, 306, 60, 6.4)])
    assert [l["char_h"] for l in lines] == [11.9, 11.9, 6.4]   # 小, far from the heading, keeps its own size


def test_a_labels_blank_is_drawn_again_under_the_bigger_label():
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((60, 120), "姓名：", fontname="china-t", fontsize=12)
    p.draw_line((98, 121), (240, 121), width=1)                # the blank, at the foot of the small label
    r, out = _convert(_scan_of(doc), _lines_for(doc), "keep")
    lines = [d for d in out[0].get_drawings() for it in d["items"] if it[0] == "l"]
    assert lines, "the blank is drawn again"
    y = lines[0]["rect"].y0
    words = [w for w in out[0].get_text("words") if "名" in w[4] or "姓" in w[4]]
    assert words and y > max(w[3] for w in words) - 2           # under the new label, not through it


def test_a_failed_recognition_is_tried_once_more():
    calls = []

    class Flaky:
        def annotate(self, picture):
            calls.append(1)
            if len(calls) == 1:
                raise TimeoutError("slow")
            return _vision_answer(_source()[0])
    doc = _scan_of(_source())
    r = so.recognise_pages(doc, [1], Flaky(), lambda k: None, lambda k, v: None, budget=5)
    assert len(calls) == 2 and r["lines"][1] and not r["failed"]


def test_picture_book_pages_are_told_from_white_paper():
    book = fitz.open()
    p = book.new_page(width=600, height=400)
    p.draw_rect(p.rect, color=None, fill=(0.75, 0.85, 0.95))            # sky to the edges
    p.draw_rect(fitz.Rect(0, 260, 600, 400), color=None, fill=(0.5, 0.7, 0.4))   # ground to the edges
    p.insert_text((40, 60), SENT, fontname="china-t", fontsize=14)
    assert so.analyse_scan(_scan_of(book)[0], _lines_for(book)[1]).picture_page
    sheet = _source(lines=(SENT,), picture=True)
    assert not so.analyse_scan(_scan_of(sheet)[0], _lines_for(sheet)[1]).picture_page


def test_a_missed_closing_quote_is_added():
    lines = so.lines_from_vision(_answer([("小熊笑著說：「我的傘很大！", 60, 100, 15)]))
    assert lines[0]["text"] == "小熊笑著說：「我的傘很大！」" and lines[0]["reach"] == 1
    assert "reach" not in so.lines_from_vision(_answer([("他說：「好。」", 60, 100, 15)]))[0]


def test_a_fill_in_template_keeps_its_place_and_gets_zhuyin_beside_it():
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((60, 100), "例：雨愈下愈大。", fontname="china-t", fontsize=14)
    p.draw_line((60, 164), (330, 164), width=1)
    for x in (120, 230):
        p.insert_text((x, 160), "愈", fontname="china-t", fontsize=14)
    r, out = _convert(_scan_of(doc), _lines_for(doc), "keep")
    page = out[0]
    assert page.get_text().count("ㄩ") >= 4                    # two in 「例：雨愈下愈大。」 (雨 ㄩˇ, 愈 ㄩˋ) and the two template ones
    low = [w for w in page.get_text("words") if w[1] > 140 and "ㄩ" in w[4]]
    assert len(low) == 2                                       # beside the template's 愈, down on its line


def _ln(text, bbox, h=15.0, block=0, para=0):
    return {"text": text, "bbox": bbox, "char_h": h, "block": block, "para": para, "chars": []}


def test_tone_look_alikes_after_zhuyin_become_tone_marks():
    assert so._ocr_noise("「ㄅㄚˋ ㄅㄚ'」") == "「ㄅㄚˋ ㄅㄚ˙」"
    assert so._ocr_noise("ㄇㄚ´ ㄇㄚ`") == "ㄇㄚˊ ㄇㄚˋ"
    assert so._ocr_noise("I'm 7:30") == "I'm 7:30"             # not after a zhuyin letter: left alone


def test_a_centred_poem_keeps_its_lines_and_sizes():
    lines = [_ln("雨落在荷葉上，", (246, 244, 350, 260), 15.5), _ln("咚咚，咚咚；", (254, 278, 342, 293), 14.8),
             _ln("雨落在我的傘上，", (237, 312, 357, 328), 14.4, para=1)]
    blocks = so.text_dict(lines)["blocks"]
    assert len(blocks) == 3                                      # one block per line, not one paragraph
    assert len({b["lines"][0]["spans"][0]["size"] for b in blocks}) == 1     # 15.5 / 14.8 / 14.4: one size


def test_list_items_and_poem_lines_are_not_joined_but_early_wraps_are():
    from zhuyin.document_extractor import TextBlock, _merge_wrapped_lines
    tb = lambda text, bbox, size=13.0: TextBlock(text=text, size=size, bbox=bbox)
    items = [tb("4. 參觀博物館時，請不要大聲說話，要排隊。", (60, 183, 560, 197)), tb("5. 午餐由學校準備。", (60, 212, 300, 225))]
    assert len(_merge_wrapped_lines(items)) == 2
    poem = [tb("我把耳朵貼近窗戶，", (226, 414, 364, 430), 17), tb("聽雨說了一整個下午的話。", (202, 447, 388, 465), 17)]
    assert len(_merge_wrapped_lines(poem)) == 2
    story = [tb("小兔子說：「謝謝你，小熊！今天是我最快樂的一", (65, 515, 505, 544), 24), tb("天。」", (65, 567, 125, 595), 24),
             tb("小熊收起雨傘，覺得心裡暖和和的。他想：原來一把傘，", (65, 634, 565, 663), 24)]
    merged = _merge_wrapped_lines(story)
    assert merged[0].text.endswith("一天。」")


def test_boxes_drawn_with_lines_are_found():
    from zhuyin.overlay_layout import _drawn_frames
    doc = fitz.open()
    p = doc.new_page()
    for a, b in (((56, 185), (567, 185)), ((56, 245), (567, 245)), ((56, 185), (56, 245)), ((567, 185), (567, 245))):
        p.draw_line(a, b, color=(0.6, 0.6, 0.6), dashes="[8 2.5] 0")
    p.draw_line((60, 400), (300, 400), color=(0, 0, 0))          # an answer line alone is no box
    assert [tuple(round(v) for v in r) for r in _drawn_frames(p)] == [(56, 185, 567, 245)]


def test_a_slash_between_readings_read_as_a_tone_mark_comes_back():
    assert so._ocr_noise("很著（ㄓㄠˊˊ ㄓㄜ）急") == "很著（ㄓㄠˊ／ㄓㄜ）急"
    assert so._ocr_noise("快樂（ㄩㄝˋ　ˊ　ㄌㄜˋ）") == "快樂（ㄩㄝˋ／ㄌㄜˋ）"
    assert so._ocr_noise("「ㄅㄚˋ　　ㄅㄚ˙」") == "「ㄅㄚˋ　　ㄅㄚ˙」"        # two syllables, no slash: unchanged


def test_a_phone_photo_page_is_made_a4(tmp_path):
    doc = fitz.open()
    p = doc.new_page(width=3024, height=4032)                  # a photo made into a PDF: one pt per pixel
    p.insert_text((300, 600), "x", fontsize=200)
    src, out = str(tmp_path / "photo.pdf"), str(tmp_path / "fitted.pdf")
    doc.save(src)
    assert so.oversized(fitz.open(src)[0])
    so.fit_pages(src, out, [1])
    r = fitz.open(out)[0].rect
    assert round(r.height) == 842 and round(r.width) == round(3024 * 842 / 4032)
    assert len(so.page_picture(fitz.open(out)[0])) < 2_000_000  # small enough for the recognition service


def test_short_lines_of_a_song_stay_lines():
    lines = [_ln("拆散我們", (120, 420, 250, 445), 22), _ln("也奪走了你的勇氣", (125, 455, 380, 480), 22)]
    assert len(so.text_dict(lines)["blocks"]) == 2
    prose = [_ln("小熊撐著一把又大又紅的雨傘，慢慢地走", (60, 100, 500, 115)), _ln("回家。", (60, 125, 110, 140))]
    assert len(so.text_dict(prose)["blocks"]) == 1
