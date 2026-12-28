"""The three layouts: keep the original page (default), picture on top / text below (reflow), and text only."""
import os
import re
import tempfile

import fitz
import pytest

import tests.test_api as t
from zhuyin.document_extractor import ScannedPdfError
from zhuyin.pipeline import convert_pdf

BOPOMOFO = re.compile(r"[ㄅ-ㄩ]")
SENT = "小熊撐著一把又大又紅的雨傘，慢慢地走回家。"


def _picture(page, rect, color=(0.3, 0.5, 0.8)):
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 40), False)
    pix.set_rect(pix.irect, tuple(int(c * 255) for c in color))
    page.insert_image(rect, pixmap=pix)


def _doc(*pages):
    """pages: lists of ("img", rect) / ("text", (x, y), text, size)."""
    doc = fitz.open()
    for items in pages:
        p = doc.new_page(width=600, height=500)
        for it in items:
            if it[0] == "img":
                _picture(p, fitz.Rect(*it[1]))
            else:
                p.insert_text(it[1], it[2], fontname="china-t", fontsize=it[3])
    return doc


def _convert(doc, **kw):
    d = tempfile.mkdtemp()
    src, out = os.path.join(d, "in.pdf"), os.path.join(d, "out.pdf")
    doc.save(src)
    r = convert_pdf(src, out, **kw)
    return r, fitz.open(out)


def test_keep_page_writes_zhuyin_in_place_on_the_original_background():
    r, out = _convert(_doc([("img", (0, 0, 600, 300)), ("text", (40, 360), SENT, 14)]))
    assert r["output_pages"] == 1 and len(out) == 1
    p = out[0]
    assert (p.rect.width, p.rect.height) == (600, 500)                 # the original page size, not A4
    assert p.get_images()                                               # the picture is still there
    words = [w for w in p.get_text("words") if "小" in w[4]]
    assert words and min(w[1] for w in words) > 300                     # the text is still under the picture, where it was
    assert BOPOMOFO.search(p.get_text())


def test_keep_page_overflow_continues_on_a_page_with_the_same_background_in_reading_order():
    doc = _doc([("img", (0, 0, 600, 300)), ("text", (40, 470), "第二段在最後。", 16)])
    doc[0].insert_textbox(fitz.Rect(40, 320, 560, 420), SENT * 6, fontname="china-t", fontsize=14)
    r, out = _convert(doc)
    assert r["output_pages"] >= 2
    assert all(p.get_images() for p in out)                              # every page shows the same picture
    first, last = out[0].get_text(), out[len(out) - 1].get_text()
    assert "最" not in first and "最" in last                            # the later block moved on with the rest, so the order holds


def test_keep_page_copies_picture_pages_and_skips_blank_ones():
    r, out = _convert(_doc([("text", (40, 100), SENT, 14)], [("img", (0, 0, 600, 500))], []))
    assert r["notes"]["image_only_pages"] == [2] and r["notes"]["blank_pages_skipped"] == [3]
    assert len(out) == 2 and out[1].get_images()


def test_keep_page_without_any_text_is_a_scan():
    with pytest.raises(ScannedPdfError):
        _convert(_doc([("img", (0, 0, 600, 500))]))


def test_text_only_leaves_pictures_out():
    r, out = _convert(_doc([("img", (0, 0, 600, 300)), ("text", (40, 360), SENT, 14)], [("img", (0, 0, 600, 500))]), mode="text")
    assert not any(p.get_images() for p in out)
    assert BOPOMOFO.search(out[0].get_text())
    assert r["notes"]["image_only_pages"] == [2] and r["notes"]["blank_pages_skipped"] == []


def test_reflow_still_puts_the_picture_on_an_a4_page():
    r, out = _convert(_doc([("img", (0, 0, 600, 300)), ("text", (40, 360), SENT, 14)]), mode="reflow")
    assert round(out[0].rect.width) == 595 and out[0].get_images()


class TestApi(t.ApiTest):
    def test_modes_and_bad_mode(self):
        pdf = _doc([("img", (0, 0, 600, 300)), ("text", (40, 360), SENT, 14)]).tobytes()
        for m in ("", "&mode=keep", "&mode=reflow", "&mode=text"):
            r = self.client.post("/api/convert?font_pt=18" + m, content=pdf, headers=t.PDF)
            assert r.status_code == 200, (m, r.text)
            pv = self.client.post("/api/preview?pages=1" + m, content=pdf, headers=t.PDF)
            assert pv.status_code == 200 and pv.content[:2] == b"\xff\xd8", m
        bad = self.client.post("/api/convert?mode=fancy", content=pdf, headers=t.PDF)
        assert bad.status_code == 422 and self.error_code(bad) == "invalid_options"


def _white_fills(page):
    return [d for d in page.get_drawings() if d.get("fill") and min(d["fill"]) > 0.95]


def test_keep_page_white_backing_only_on_dark_background_and_only_when_wanted():
    from zhuyin.layout import LayoutOptions
    dark = fitz.open()
    p = dark.new_page(width=600, height=500)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 40), False)
    pix.set_rect(pix.irect, (40, 60, 90))                                   # a dark picture behind the text
    p.insert_image(p.rect, pixmap=pix)
    p.insert_text((40, 100), SENT, fontname="china-t", fontsize=14)
    _, on = _convert(dark)
    _, off = _convert(dark, options=LayoutOptions(backing=False))
    assert _white_fills(on[0]) and not _white_fills(off[0])
    _, light = _convert(_doc([("text", (40, 100), SENT, 14)]))               # plain white page: nothing to back
    assert not _white_fills(light[0])


class TestBackingApi(t.ApiTest):
    def test_backing_switch(self):
        pdf = _doc([("text", (40, 100), SENT, 14)]).tobytes()
        assert self.client.post("/api/convert?backing=0", content=pdf, headers=t.PDF).status_code == 200
        bad = self.client.post("/api/preview?backing=maybe", content=pdf, headers=t.PDF)
        assert bad.status_code == 422 and self.error_code(bad) == "invalid_options"


def test_worksheet_blanks_and_symbols_survive_cleaning():
    from zhuyin.pdf_service import clean_text
    assert clean_text("樹葉變成（　　　）色。") == "樹葉變成（　　　）色。"     # the blank to write in stays
    assert clean_text("藏在＿＿＿＿裡") == "藏在＿＿＿＿裡"
    assert clean_text("① 考了½") == "①考了½" and clean_text("25℃") == "25℃"
    assert clean_text("Hello   world  你好") == "Hello world 你好"        # a word and Chinese keep their space (review 2026-12-28)
    assert clean_text("apple 蘋果") == "apple 蘋果" and clean_text("中 文") == "中文"


def test_two_columns_are_read_one_after_the_other():
    """Lines at the same height in two columns used to be interleaved and joined into one paragraph."""
    from zhuyin.document_extractor import extract_document
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((200, 60), "我們的小農場", fontname="china-t", fontsize=20)
    left = ["左欄第一行的文字很長很長很長", "左欄第二行的文字很長很長很長", "左欄第三行的文字很長很長很長"]
    right = ["右欄第一行的文字很長很長很長", "右欄第二行的文字很長很長很長", "右欄第三行的文字很長很長很長"]
    for k, (a, b) in enumerate(zip(left, right)):
        p.insert_text((50, 120 + 20 * k), a, fontname="china-t", fontsize=14)
        p.insert_text((320, 120 + 20 * k), b, fontname="china-t", fontsize=14)
    d = tempfile.mkdtemp()
    src = os.path.join(d, "in.pdf")
    doc.save(src)
    text = "".join(t.text for pc in extract_document(src) for t in pc.texts)
    assert text == "我們的小農場" + "".join(left) + "".join(right)
    from zhuyin.overlay_layout import _page_blocks
    with fitz.open(src) as d2:
        assert "".join(t.text for t, _ in _page_blocks(d2[0])[0]) == text


def test_keep_page_centred_title_stays_on_one_line_at_a_large_size():
    from zhuyin.layout import LayoutOptions
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((200, 70), "我們的社區小農場", fontname="china-t", fontsize=26)       # centred on the page
    p.insert_text((250, 100), "三年二班", fontname="china-t", fontsize=12)
    p.insert_text((50, 160), SENT, fontname="china-t", fontsize=13)
    _, out = _convert(doc, options=LayoutOptions(30))
    title = [w for w in out[0].get_text("words") if any(c in w[4] for c in "我們的社區小農場") and w[1] < 140]
    assert all(c in "".join(w[4] for w in title) for c in "我們的社區小農場")
    assert len({round(w[1]) for w in title}) == 1                                       # all eight characters on one line


class TestPreviewPages(t.ApiTest):
    def test_preview_can_show_every_output_page(self):
        doc = fitz.open()
        p = doc.new_page()
        p.insert_textbox(fitz.Rect(40, 40, 560, 800), SENT * 30, fontname="china-t", fontsize=12)
        pdf = doc.tobytes()
        first = self.client.post("/api/preview?pages=1&font_pt=30&mode=reflow", content=pdf, headers=t.PDF)
        n = int(first.headers["x-output-pages"])
        assert n >= 2 and first.headers["x-output-page"] == "1"
        second = self.client.post("/api/preview?pages=1&font_pt=30&mode=reflow&out=2", content=pdf, headers=t.PDF)
        assert second.headers["x-output-page"] == "2" and second.content != first.content
        past = self.client.post("/api/preview?pages=1&font_pt=30&mode=reflow&out=999", content=pdf, headers=t.PDF)
        assert past.headers["x-output-page"] == str(n)                                  # clamped to the last page


def test_keep_page_lines_too_tall_for_their_place_never_overlap():
    """A poem: one short line per block, close together. At a large size a line no longer fits above the next one;
    it must move on instead of being written over it."""
    from zhuyin.layout import LayoutOptions
    doc = fitz.open()
    p = doc.new_page()
    for k, line in enumerate(["雨落在屋頂上，", "滴答，滴答；", "雨落在荷葉上，", "咚咚，咚咚；"]):
        p.insert_text((220, 120 + 28 * k), line, fontname="china-t", fontsize=16)
    _, out = _convert(doc, options=LayoutOptions(40, 4, 20))
    for page in out:
        rows = sorted({round(w[3]) for w in page.get_text("words") if any("一" <= ch <= "鿿" for ch in w[4])})
        assert all(b - a >= 40 for a, b in zip(rows, rows[1:])), rows          # 40 pt characters: lines at least a character apart


def test_a_page_of_tables_gets_zhuyin_in_its_cells(tmp_path):
    """Keep-page: the text in a bordered table's cells is written back with zhuyin in its cell (2026-12-27; it used to be
    kept as it is), and such a page is never reported as a scanned / picture-only page."""
    import fitz
    from zhuyin.pipeline import convert_pdf
    d = fitz.open()
    p = d.new_page()
    p.insert_font(fontname="n", fontfile="zhuyin/fonts/NotoSansTC-Regular.ttf")
    p.insert_text((60, 60), "小熊撐著一把又大又紅的雨傘，慢慢地走回家。", fontname="n", fontsize=14)
    t = d.new_page()
    t.insert_font(fontname="n", fontfile="zhuyin/fonts/NotoSansTC-Regular.ttf")
    for r in range(4):
        for c in range(3):
            x, y = 60 + c * 150, 100 + r * 30
            t.draw_rect(fitz.Rect(x, y, x + 150, y + 30))
            t.insert_text((x + 8, y + 20), "春天", fontname="n", fontsize=12)
    src = tmp_path / "in.pdf"
    d.save(src)
    r = convert_pdf(str(src), str(tmp_path / "out.pdf"), mode="keep")
    assert r["notes"]["image_only_pages"] == []
    assert r["notes"]["tables_kept_as_image"] == 0
    assert r["output_pages"] == 2
    page = fitz.open(str(tmp_path / "out.pdf"))[1]
    assert page.get_text().count("春") == 12 and "ㄔㄨㄣ" in page.get_text().replace("\n", "")
    words = [w for w in page.get_text("words") if "春" in w[4]]
    for x, y in ((60 + c * 150, 100 + r * 30) for r in range(4) for c in range(3)):     # each in its own cell
        assert any(x <= w[0] and w[2] <= x + 150 and y <= w[1] and w[3] <= y + 30 for w in words)


def test_a_cell_too_full_for_its_text_stays_as_it_is(tmp_path):
    import fitz
    from zhuyin.pipeline import convert_pdf
    d = fitz.open()
    p = d.new_page()
    p.insert_font(fontname="n", fontfile="zhuyin/fonts/NotoSansTC-Regular.ttf")
    p.insert_text((60, 60), "小熊撐著一把又大又紅的雨傘，慢慢地走回家。", fontname="n", fontsize=14)
    for r in range(2):
        for c in range(2):
            x, y = 60 + c * 60, 100 + r * 16
            p.draw_rect(fitz.Rect(x, y, x + 60, y + 16))
            p.insert_text((x + 2, y + 12), "又大又紅" if (r, c) != (1, 1) else "春", fontname="n", fontsize=10)
    src = tmp_path / "in.pdf"
    d.save(src)
    r = convert_pdf(str(src), str(tmp_path / "out.pdf"), mode="keep")
    assert r["notes"]["tables_kept_as_image"] == 1           # a cell left as it is: the table is reported


def test_drop_cap_and_columns_under_a_title():
    """A magazine page: a title and byline above the left column only, then two columns whose first paragraph starts with a
    drop cap (繪 | 本發源於...). The columns are still found (left read first) and the drop cap rejoins its paragraph."""
    from zhuyin.document_extractor import TextBlock, _ordered_paragraphs

    def tb(x0, y0, x1, y1, text, size=10.0):
        return TextBlock(text=text, bbox=(x0, y0, x1, y1), size=size)

    blocks = [tb(72, 469, 363, 490, "親子共讀享受親密時光", 24), tb(73, 499, 134, 510, "◎圖/文鄭惠雯", 8),
              tb(70, 661, 101, 689, "繪", 29), tb(101, 661, 270, 671, "本發源於十九世紀的英國。當時有"),
              tb(101, 678, 270, 688, "一位優秀的雕刻師父與另一位印刷"), tb(70, 696, 270, 706, "師父，為試驗高超的彩色印刷技術，因而"),
              tb(70, 713, 270, 723, "物色三位插畫家共同創作圖文結合的新作"),
              tb(299, 661, 499, 671, "物，並且在推出後受到歡迎，蔚為風潮。"), tb(299, 678, 499, 688, "著名的凱迪克便是三個插畫家之一，其為"),
              tb(299, 696, 499, 706, "繪本奠立典範，並且成為最具影響力的繪")]
    out = _ordered_paragraphs(blocks, 612)
    texts = [b.text for b in out]
    assert texts[0] == "親子共讀享受親密時光"
    body = "".join(texts[2:])
    assert body.startswith("繪本發源於十九世紀的英國。當時有一位優秀的雕刻師父")
    assert body.index("物色三位插畫家") < body.index("物，並且在推出後")      # the left column is read first


def test_one_sentence_a_line_stays_apart():
    """A block whose lines stop short of its right edge (one sentence a line) is not joined into one paragraph."""
    from zhuyin.document_extractor import _text_blocks
    doc = fitz.open()
    p = doc.new_page()
    tw = fitz.TextWriter(p.rect)
    font = fitz.Font("china-t")
    for k, line in enumerate(["今天天氣很好，我們一起去公園散步吧。", "小狗跑得好快。", "小鳥在唱歌。"]):
        tw.append((60, 100 + k * 24), line, font=font, fontsize=16)
    tw.write_text(p)
    texts = [b.text for b in _text_blocks(p)]
    assert "小狗跑得好快。" in texts and "小鳥在唱歌。" in texts
