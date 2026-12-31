"""Tests and worksheets from school (2026-12-29): rare characters, zhuyin fonts, vertical text."""
import os
import tempfile
import unittest

import fitz

from zhuyin.nlp_service import get_pinyin
from zhuyin.pdf_service import is_zhuyin_font
from zhuyin.inline_layout import _erase_runs


class RareSimplifiedForms(unittest.TestCase):
    def test_characters_t2s_makes_rare_keep_their_reading_and_dont_shift_the_rest(self):
        zy = [r.get("zy") for r in get_pinyin(["甘藷落地生根"])[0]]
        self.assertEqual(zy, ["ㄍㄢ", "ㄕㄨˇ", "ㄌㄨㄛˋ", "ㄉㄧˋ", "ㄕㄥ", "ㄍㄣ"])
        zy = [r.get("zy") for r in get_pinyin(["紅蟳米糕"])[0]]
        self.assertEqual(zy, ["ㄏㄨㄥˊ", "ㄒㄩㄣˊ", "ㄇㄧˇ", "ㄍㄠ"])


class ZhuyinFonts(unittest.TestCase):
    def test_names(self):
        for name in ("書法居中（注音一）", "文鼎標楷注音", "BCDJEE+BpmfZihiSans-Regular", "APFRWH+ZhuYinNREG-Md",
                     "書法中楷（注音一".encode("utf-8").decode("latin-1")):
            self.assertTrue(is_zhuyin_font(name), name)
        self.assertTrue(is_zhuyin_font("文鼎注音窄字".encode("cp950").decode("latin-1")))   # a Big5 name read as Latin-1
        self.assertFalse(is_zhuyin_font("標楷體".encode("cp950").decode("latin-1")))
        for name in ("標楷體", "Arial Unicode MS", "NotoSansTC-Regular", "DFKaiShu-SB-Estd-BF"):
            self.assertFalse(is_zhuyin_font(name), name)


class EraseMarks(unittest.TestCase):
    def ch(self, c, x0, y0, size=20):
        return (c, fitz.Rect(x0, y0, x0 + size, y0 + size), size, y0 + 0.88 * size)

    def test_a_column_is_one_mark_and_a_kept_box_is_never_touched(self):
        col = [self.ch(c, 100, 100 + 20 * i) for i, c in enumerate("拓荒者們")]
        groups = [[[q]] for q in col]                     # vertical text: one character a line
        jobs = [(q, 14, "ㄊㄨㄛˋ", 3) for q in col]
        self.assertEqual(len(_erase_runs(groups, jobs)), 1)
        keep = [fitz.Rect(104, 138, 140, 176)]            # a zhuyin-font glyph's big box beside the column
        marks = _erase_runs(groups, jobs, keep)
        self.assertTrue(all(not m.intersects(k) for m in marks for k in keep))
        self.assertTrue(all(any(m.intersects(q[1]) for m in marks) for q in col[:1] + col[3:]))


class InlineLeavesZhuyinFontText(unittest.TestCase):
    def test_a_question_set_in_a_zhuyin_font_stays_and_is_not_answered(self):
        from zhuyin.pipeline import convert_pdf
        font = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
        if not os.path.exists(font):
            self.skipTest("needs a second font file to stand in for a zhuyin font")
        from unittest import mock
        import zhuyin.inline_layout as il
        real = il.is_zhuyin_font
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(il, "is_zhuyin_font", lambda n: "ArialUnicode" in n or real(n)):
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 100), "肩負神", fontname="china-t", fontsize=16)
            page.insert_font(fontname="ZhuYinTest", fontfile=font)
            page.insert_text((120, 100), "聖", fontname="ZhuYinTest", fontsize=16)   # stands in for 「ㄕㄥˋ」
            page.insert_text((136, 100), "的使命", fontname="china-t", fontsize=16)
            src, out = os.path.join(d, "in.pdf"), os.path.join(d, "out.pdf")
            doc.save(src)
            convert_pdf(src, out, None, None, "inline")
            with fitz.open(out) as o:
                spans = [s for b in o[0].get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]]
            kept = [s for s in spans if "ArialUnicode" in s["font"] and "聖" in s["text"]]
            redrawn = [s for s in spans if "ArialUnicode" not in s["font"] and "聖" in s["text"]]
            others = [s for s in spans if "ArialUnicode" not in s["font"] and "使" in s["text"]]
            self.assertTrue(others, "the rest of the line is drawn again with zhuyin")
            self.assertTrue(kept, "the question's glyph must stay")
            self.assertFalse(redrawn, "the answer must not be printed")


class ScannedTests(unittest.TestCase):
    def test_a_mark_with_no_width_is_not_cut_out(self):
        from zhuyin.inline_layout import _unread_marks
        ln = {"char_h": 12, "bbox": (100, 100, 200, 112),
              "cover": [(150, 98, 150, 114), (160, 98, 158, 114), (170, 98, 176, 114)]}   # none, reversed, a real one
        self.assertEqual([round(m.x0) for m in _unread_marks(ln)], [170])

    def test_patches_go_in_as_one_picture(self):
        from zhuyin.overlay_layout import _cover
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 100), "一二三", fontname="china-t", fontsize=14)
        erase = [(fitz.Rect(72 + 15 * i, 86, 86 + 15 * i, 102), (1, 1, 1)) for i in range(200)]
        _cover(page, erase)
        self.assertEqual(len(page.get_images()), 1)


class VerticalColumns(unittest.TestCase):
    @staticmethod
    def line(text, x0, y0, w=20, h=20):
        return {"bbox": (x0, y0, x0 + w, y0 + h), "spans": [{"text": text}]}

    def test_a_number_set_across_in_a_vertical_title_is_still_vertical(self):
        from zhuyin.document_extractor import _one_column
        col = [self.line(c, 100, 40 + 22 * i) for i, c in enumerate("臺南市和順國小")]
        col.append(self.line("112", 100, 40 + 22 * 7, w=22, h=12))
        col += [self.line(c, 100, 60 + 22 * (8 + i)) for i, c in enumerate("學年度")]
        self.assertTrue(_one_column(col))

    def test_short_lines_of_a_list_are_not_vertical_text(self):
        from zhuyin.document_extractor import _one_column
        rows = [self.line(t, 100, 40 + 22 * i, w=20 * len(t)) for i, t in enumerate(["是", "否", "123", "甲乙"])]
        self.assertFalse(_one_column(rows))                       # half of them longer than one character
        side = [self.line("一", 100, 40), self.line("二", 160, 62), self.line("三", 100, 84), self.line("12", 100, 106)]
        self.assertFalse(_one_column(side))                       # not in one column


class ShakyMarks(unittest.TestCase):
    def test_digits_read_on_one_box_are_left_as_they_are(self):
        from zhuyin.inline_layout import _shaky_marks
        one = ("1", fitz.Rect(100, 196, 124, 208), 20, 206)
        two = ("2", fitz.Rect(100, 197, 124, 213), 20, 211)
        han = ("小", fitz.Rect(100, 170, 124, 194), 20, 190)
        ok = ("3", fitz.Rect(130, 197, 140, 213), 20, 211)
        groups = [[[han]], [[one]], [[two]], [[ok]]]
        self.assertEqual(_shaky_marks(groups), {id(one), id(two)})


class FullFontNames(unittest.TestCase):
    def test_a_name_cut_short_gets_the_pages_full_name(self):
        from zhuyin.pdf_service import _full_font_names

        class Page:
            def get_fonts(self):
                return [(1, "ttf", "Type0", "BCDIEE+書法空白加框（注音一）", "F7", "Identity-H"), (2, "ttf", "Type0", "BCDEEE+標楷體", "F3", "")]
        data = {"blocks": [{"lines": [{"spans": [{"font": "書法空白加框（注"}, {"font": "標楷體"}]}]}]}
        spans = _full_font_names(Page(), data)["blocks"][0]["lines"][0]["spans"]
        self.assertEqual([sp["font"] for sp in spans], ["書法空白加框（注音一）", "標楷體"])
        self.assertTrue(is_zhuyin_font(spans[0]["font"]))

    def test_a_short_name_fitting_two_zhuyin_fonts_is_a_zhuyin_font(self):
        from zhuyin.pdf_service import _full_font_names

        class Page:
            def get_fonts(self):
                return [(1, "", "", "A+書法中楷加框（注音一）", "", ""), (2, "", "", "B+書法中楷加框（注音填空）", "", "")]
        data = {"blocks": [{"lines": [{"spans": [{"font": "書法中楷加框（注"}]}]}]}
        self.assertTrue(is_zhuyin_font(_full_font_names(Page(), data)["blocks"][0]["lines"][0]["spans"][0]["font"]))


class InlineKeepsWhatItCannotRedraw(unittest.TestCase):
    def convert(self, build):
        from zhuyin.pipeline import convert_pdf
        with tempfile.TemporaryDirectory() as d:
            doc = fitz.open()
            page = doc.new_page()
            build(page)
            src, out = os.path.join(d, "in.pdf"), os.path.join(d, "out.pdf")
            doc.save(src)
            convert_pdf(src, out, None, None, "inline")
            with fitz.open(out) as o:
                return [(c["c"], fitz.Rect(c["bbox"]), s["font"]) for b in o[0].get_text("rawdict")["blocks"]
                        for l in b.get("lines", []) for s in l["spans"] for c in s["chars"] if c["c"].strip()]

    def test_a_character_our_font_lacks_stays(self):
        from zhuyin.inline_layout import _drawable
        self.assertFalse(_drawable("毎"))
        self.assertTrue(_drawable("每"))

    def test_an_answer_inside_a_box_is_not_erased(self):
        def build(page):
            page.insert_text((72, 100), "比大小：", fontname="china-t", fontsize=14)
            page.insert_text((128, 102), "□", fontname="china-t", fontsize=18)
            page.insert_text((132, 98), "＞", fontname="china-t", fontsize=8, color=(1, 0, 0))   # the answer in the box
            page.insert_text((150, 100), "五比三大", fontname="china-t", fontsize=14)
        chars = self.convert(build)
        self.assertIn("＞", [c for c, _r, _f in chars])

    def test_a_circled_number_made_of_two_marks_stays_whole(self):
        def build(page):
            page.insert_text((72, 100), "選出答案：", fontname="china-t", fontsize=14)
            page.insert_text((140, 100), "○", fontname="china-t", fontsize=12)
            page.insert_text((144, 98), "1", fontname="helv", fontsize=7)                    # Word's 「①」
            page.insert_text((156, 100), "三十六個蘋果", fontname="china-t", fontsize=14)
        chars = self.convert(build)
        self.assertIn("○", [c for c, _r, _f in chars])
        ones = [(r, f) for c, r, f in chars if c == "1"]
        self.assertTrue(ones and all("Noto" not in f for _r, f in ones))                 # the 1 left as it was


class RegionsOffThePage(unittest.TestCase):
    def test_a_region_off_the_page_gives_no_picture_and_no_crash(self):
        from zhuyin.document_extractor import _render_regions
        with tempfile.TemporaryDirectory() as d:
            doc = fitz.open()
            doc.new_page().insert_text((72, 100), "小熊撐著雨傘", fontname="china-t", fontsize=14)
            src = os.path.join(d, "in.pdf")
            doc.save(src)
            out = _render_regions(src, 0, [fitz.Rect(-80, 300, -10, 360), fitz.Rect(60, 80, 200, 110)], [])
            self.assertIsNone(out[0])                     # off the page: nothing to show
            self.assertIsNotNone(out[1])


class VerticalScans(unittest.TestCase):
    """A scanned answer key set in columns (2026-12-31)."""

    def test_flat_brackets_are_vertical_forms_and_stay(self):
        from zhuyin.inline_layout import _lying_flat
        self.assertTrue(_lying_flat("（", fitz.Rect(0, 0, 13, 4)))       # ︵ read as （
        self.assertFalse(_lying_flat("（", fitz.Rect(0, 0, 5, 14)))
        self.assertFalse(_lying_flat("一", fitz.Rect(0, 0, 13, 2)))

    def test_a_character_in_a_column_is_covered_with_the_paper_beside_it(self):
        """Above and below a character in a column are other characters: the patch takes the paper between the columns
        (taken from above and below, each covered character left a dark streak)."""
        from zhuyin.overlay_layout import _cover
        doc = fitz.open()
        page = doc.new_page(width=200, height=300)
        for i in range(8):                                    # a column of black squares, close together
            page.draw_rect(fitz.Rect(90, 40 + 22 * i, 110, 60 + 22 * i), color=None, fill=(0, 0, 0))
        img = fitz.open()                                     # as a scan: the page as one picture
        scan = img.new_page(width=200, height=300)
        scan.insert_image(scan.rect, pixmap=page.get_pixmap(dpi=100))
        target = fitz.Rect(90, 106, 110, 126)
        _cover(scan, [(target, (1, 1, 1))])
        pix = scan.get_pixmap(dpi=100, clip=target + (2, 2, -2, -2), colorspace=fitz.csGRAY)
        self.assertGreater(min(pix.samples), 200)


class SchoolTests1231(unittest.TestCase):
    """50 tests from another test bank (2026-12-31)."""

    def test_text_under_a_white_box_is_not_read(self):
        """A test's 「單位：公尺」 under a white box (and answers under white boxes): 字旁注音 wrote them on top."""
        from zhuyin.pdf_service import page_text
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 100), "小熊撐著雨傘", fontname="china-t", fontsize=14)
        page.insert_text((72, 200), "單位公尺", fontname="china-t", fontsize=14)
        page.draw_rect(fitz.Rect(60, 180, 200, 210), color=None, fill=(1, 1, 1))
        text = "".join(c["c"] for b in page_text(page, "rawdict")["blocks"] for l in b.get("lines", [])
                       for s in l["spans"] for c in s["chars"])
        self.assertIn("小熊撐著雨傘", text)
        self.assertNotIn("公尺", text)
        dict_text = "".join(s["text"] for b in page_text(page)["blocks"] for l in b.get("lines", []) for s in l["spans"])
        self.assertNotIn("公尺", dict_text)

    def test_more_zhuyin_font_names(self):
        for name in ("書法中楷（破音二）", "StdKaiZuinnEG-Md"):
            self.assertTrue(is_zhuyin_font(name), name)
        self.assertFalse(is_zhuyin_font("DFKaiShu-SB-Estd-BF"))

    def test_ink_between_characters_means_zhuyin_is_already_there(self):
        """A phone photo of text printed with zhuyin too small to be read: the gaps between characters hold ink."""
        from zhuyin.scan_ocr import zhuyin_between
        doc = fitz.open()
        page = doc.new_page()
        chars = []
        for i, c in enumerate("口試等待期間的秩序"):
            x = 60 + i * 24
            page.insert_text((x, 100), c, fontname="china-t", fontsize=14)
            chars.append((c, (x, 88, x + 14, 102)))
        plain = [{"chars": list(chars), "text": "口試等待期間的秩序"}]
        self.assertFalse(zhuyin_between(page, plain, []))
        for i in range(8):                                  # tiny marks in each gap, where zhuyin would be
            x = 60 + i * 24 + 16
            page.draw_rect(fitz.Rect(x, 90, x + 4, 98), color=None, fill=(0, 0, 0))
        self.assertTrue(zhuyin_between(page, plain, []))

    def test_coloured_ink_is_told_from_black_print(self):
        from zhuyin.inline_layout import _coloured_ink
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 100), "課", fontname="china-t", fontsize=20, color=(0.1, 0.2, 0.9))
        page.insert_text((72, 150), "課", fontname="china-t", fontsize=20)
        blue = ("課", fitz.Rect(72, 82, 92, 102), 20, 0)
        black = ("課", fitz.Rect(72, 132, 92, 152), 20, 0)
        got = _coloured_ink(page, [[[blue, black]]])
        self.assertIn(id(blue), got)
        self.assertNotIn(id(black), got)

    def test_a_paragraph_with_no_chinese_is_left_as_it_is(self):
        """字旁注音 draws nothing again in English or numbers alone (a handwritten English answer came out jumbled)."""
        from zhuyin.pipeline import convert_pdf
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 100), "小熊撐著一把又大又紅的雨傘。", fontname="china-t", fontsize=14)
        page.insert_text((72, 200), "What do you want?", fontname="helv", fontsize=14)
        d = tempfile.mkdtemp()
        doc.save(os.path.join(d, "in.pdf"))
        convert_pdf(os.path.join(d, "in.pdf"), os.path.join(d, "out.pdf"), None, None, "inline")
        out = fitz.open(os.path.join(d, "out.pdf"))[0]
        spans = [s for b in out.get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]]
        english = [s for s in spans if "want" in s["text"]]
        self.assertTrue(english and all("Noto" not in s["font"] and abs(s["size"] - 14) < 0.5 for s in english))
        self.assertTrue(any("Noto" in s["font"] for s in spans if "熊" in s["text"]))

    def test_a_zhuyin_font_family_carries_the_text_together(self):
        """書法中楷（注音一） and （破音二） each under half the page, together the body: written again, not kept as pictures."""
        from zhuyin.document_extractor import _text_fonts
        span = lambda font, text: {"font": font, "text": text}
        data = {"blocks": [{"lines": [{"spans": [span("書法中楷（注音一）", "小熊撐著一把又大又紅的雨傘慢慢地走回家" * 2),
                                                 span("書法中楷（破音二）", "大家一起走回家一路上說說笑笑真開心呀" * 2),
                                                 span("DFKaiShu-SB-Estd-BF", "老師說今天要考試請大家好好準備" * 2)]}]}]}
        self.assertEqual(_text_fonts(data), {"書法中楷（注音一）", "書法中楷（破音二）"})
        self.assertFalse(is_zhuyin_font("書法中楷（破音二）", readings=False))
        self.assertTrue(is_zhuyin_font("書法中楷（注音一）", readings=False))
