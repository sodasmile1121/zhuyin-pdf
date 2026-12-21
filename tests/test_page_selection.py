"""Page selection, duplicate-text merging, and bordered tables kept as is."""
import os
import re
import tempfile
import unittest

import fitz

from zhuyin.pipeline import convert_pdf
from zhuyin.document_extractor import extract_document
from zhuyin.page_selection import MAX_PAGES, PageSelectionError, parse_page_selection


def make_pdf(path, n_pages, text=lambda i: f"第{'零一二三四五六七八九十'[i % 11]}頁的內容"):
    doc = fitz.open()
    for i in range(1, n_pages + 1):
        page = doc.new_page()
        page.insert_text((72, 100), text(i), fontname="china-t", fontsize=14)
    doc.save(path)
    doc.close()


class TestParse(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_page_selection("1-5, 8, 10-12", 20), [1, 2, 3, 4, 5, 8, 10, 11, 12])
        self.assertEqual(parse_page_selection("１－５，８、１０－１２", 20), [1, 2, 3, 4, 5, 8, 10, 11, 12])
        self.assertEqual(parse_page_selection(" 1 - 3 ,  7 ", 20), [1, 2, 3, 7])

    def test_output_is_in_book_order_and_deduplicated(self):
        self.assertEqual(parse_page_selection("8, 1-3", 10), [1, 2, 3, 8])
        self.assertEqual(parse_page_selection("3, 1-4, 2", 10), [1, 2, 3, 4])

    def test_default_all_pages_within_limit(self):
        self.assertEqual(parse_page_selection(None, 30), list(range(1, 31)))
        self.assertEqual(parse_page_selection("  ", 5), [1, 2, 3, 4, 5])

    def test_default_over_limit_asks_user_to_choose(self):
        with self.assertRaisesRegex(PageSelectionError, "31 頁.*30 頁.*指定"):
            parse_page_selection(None, 31)

    def test_limit_counts_selected_pages_not_total(self):
        self.assertEqual(len(parse_page_selection("11-40", 40)), 30)
        with self.assertRaisesRegex(PageSelectionError, "超過 30 頁"):
            parse_page_selection("10-40", 40)
        with self.assertRaisesRegex(PageSelectionError, "超過 30 頁"):
            parse_page_selection("1-99999999", 99999999)

    def test_errors(self):
        with self.assertRaisesRegex(PageSelectionError, "超出範圍.*只有 24 頁.*第 30 頁"):
            parse_page_selection("1-3, 30", 24)
        with self.assertRaisesRegex(PageSelectionError, "超出範圍"):
            parse_page_selection("25", 24)
        with self.assertRaisesRegex(PageSelectionError, "從 1 開始"):
            parse_page_selection("0", 24)
        with self.assertRaisesRegex(PageSelectionError, "顛倒.*5-3.*3-5"):
            parse_page_selection("5-3", 24)
        for bad in ("abc", "1-", "-3", "1,,2", "1-2-3", "第3頁", "1;a"):
            with self.assertRaisesRegex(PageSelectionError, "格式看不懂"):
                parse_page_selection(bad, 24)


class TestWithPdf(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def test_selected_pages_come_out_in_book_order(self):
        src = self.path("ten.pdf")
        make_pdf(src, 10)
        pcs = extract_document(src, pages="8, 1-3")
        self.assertEqual([pc.src_no for pc in pcs], [1, 2, 3, 8])
        out = self.path("out.pdf")
        convert_pdf(src, out, pages="8, 1-3")
        with fitz.open(out) as doc:
            self.assertEqual(len(doc), 4)
            texts = [re.sub(r"[ㄅ-ㄩˊˇˋ˙\s]", "", p.get_text()) for p in doc]
        self.assertEqual([re.search(r"第(.)頁", t).group(1) for t in texts], ["一", "二", "三", "八"])

    def test_forty_pages(self):
        src = self.path("forty.pdf")
        make_pdf(src, 40)
        with self.assertRaisesRegex(PageSelectionError, "40 頁"):
            extract_document(src)
        with self.assertRaisesRegex(PageSelectionError, "超過 30 頁"):
            extract_document(src, pages="1-31")
        self.assertEqual(len(extract_document(src, pages="11-40")), 30)

    def test_duplicate_drawn_text_is_kept_once(self):
        src = self.path("dup.pdf")
        doc = fitz.open()
        page = doc.new_page()
        for dx in (0, 0.8):                    # the same text drawn twice (simulating bold/shadow)
            page.insert_text((72 + dx, 100 + dx), "老樹坑可以怎麼辦，我們一起幫忙想想看！", fontname="china-t", fontsize=14)
        page.insert_text((72, 200), "另一段不一樣的文字。", fontname="china-t", fontsize=14)
        doc.save(src)
        doc.close()
        texts = [t.text for pc in extract_document(src) for t in pc.texts]
        self.assertEqual(texts.count("老樹坑可以怎麼辦，我們一起幫忙想想看！"), 1)
        self.assertIn("另一段不一樣的文字。", texts)


class TestTables(unittest.TestCase):
    def test_bordered_table_is_kept_as_image_and_text_outside_is_still_annotated(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "table.pdf")
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 80), "表格上面的題目", fontname="china-t", fontsize=14)
            x0, y0, cw, ch = 72, 120, 100, 30
            for r in range(3):
                for c in range(3):
                    rect = fitz.Rect(x0 + c * cw, y0 + r * ch, x0 + (c + 1) * cw, y0 + (r + 1) * ch)
                    page.draw_rect(rect, color=(0, 0, 0), width=0.8)
                    page.insert_text((rect.x0 + 5, rect.y0 + 20), f"格{r}{c}", fontname="china-t", fontsize=11)
            page.insert_text((72, 300), "表格下面的題目", fontname="china-t", fontsize=14)
            doc.save(src)
            doc.close()
            log = []
            pcs = extract_document(src, log)
            all_text = "".join(t.text for pc in pcs for t in pc.texts)
            self.assertEqual([r["reason"] for r in log], ["有框線表格"])
            self.assertIn("表格上面的題目", all_text)
            self.assertIn("表格下面的題目", all_text)
            self.assertNotIn("格0", all_text)          # text inside the table is not extracted
            self.assertEqual(sum(len(pc.images) for pc in pcs), 0)       # the table is not placed at the top of the page
            kinds = [type(e).__name__ for e in pcs[0].flow]
            self.assertEqual(kinds, ["TextBlock", "ImageBlock", "TextBlock"])   # question, table, question: the original vertical order is kept


if __name__ == "__main__":
    unittest.main()
