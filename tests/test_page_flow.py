"""Text-only source pages flow into each other; pages with images keep their own pages."""
import os
import tempfile
import unittest

import fitz

from zhuyin.document_extractor import ImageBlock, PageContent, TextBlock
from zhuyin.layout import merge_text_pages
from zhuyin.pipeline import convert_pdf

LONG = "這是一個很長的段落，" * 4          # 40 characters, no sentence end


def page(*blocks, images=(), no=1, kind="一般頁", fill=0.9):
    return PageContent(texts=list(blocks), images=list(images), src_no=no, kind=kind, fill=fill)


def block(text, size=12.0, align="left"):
    return TextBlock(text=text, size=size, align=align)


class MergeTest(unittest.TestCase):
    def test_unfinished_paragraph_is_joined_across_the_page_break(self):
        merged = merge_text_pages([page(block("標題", align="center"), block(LONG), no=1), page(block("接下去的文字。"), block("下一段。"), no=2)])
        self.assertEqual(len(merged), 1)
        texts = [t.text for t in merged[0][0].texts]
        self.assertEqual(texts, ["標題", LONG + "接下去的文字。", "下一段。"])
        self.assertEqual(merged[0][1], 0)

    def test_finished_paragraph_is_not_joined_but_the_pages_still_flow(self):
        merged = merge_text_pages([page(block(LONG + "結束。"), no=1), page(block("新的一段。"), no=2)])
        self.assertEqual(len(merged), 1)
        self.assertEqual([t.text for t in merged[0][0].texts], [LONG + "結束。", "新的一段。"])

    def test_a_heading_without_punctuation_is_not_joined(self):
        merged = merge_text_pages([page(block(LONG + "。"), block("第二章 小熊"), no=1), page(block("故事開始了。"), no=2)])
        self.assertEqual([t.text for t in merged[0][0].texts], [LONG + "。", "第二章 小熊", "故事開始了。"])

    def test_a_page_that_stops_early_keeps_its_page_break(self):
        merged = merge_text_pages([page(block(LONG), no=1, fill=0.4), page(block("新的一頁。"), no=2)])
        self.assertEqual([i for _, i in merged], [0, 1])
        merged = merge_text_pages([page(block(LONG), no=1), page(block("接著。"), no=2, fill=0.3), page(block("第三頁。"), no=3)])
        self.assertEqual([i for _, i in merged], [0, 2])         # pages 1 and 2 flow; page 2 is short, so page 3 starts a new page

    def test_pages_with_images_are_left_alone(self):
        img = ImageBlock(jpeg=b"x", width_pt=100, height_pt=100, bbox=(0, 0, 100, 100))
        pages = [page(block(LONG), no=1), page(block("圖頁。"), images=[img], no=2), page(block("文字。"), no=3)]
        merged = merge_text_pages(pages)
        self.assertEqual([i for _, i in merged], [0, 1, 2])
        self.assertIs(merged[1][0], pages[1])

    def test_spreads_are_left_alone(self):
        pages = [page(block(LONG), no=1, kind="跨頁切開（左）"), page(block("右半。"), no=1, kind="跨頁切開（右）")]
        self.assertEqual([i for _, i in merge_text_pages(pages)], [0, 1])

    def test_the_originals_are_not_modified(self):
        a, b = page(block(LONG), no=1), page(block("下一頁。"), no=2)
        merge_text_pages([a, b])
        self.assertEqual([t.text for t in a.texts], [LONG])
        self.assertEqual([t.text for t in b.texts], ["下一頁。"])


class EndToEndTest(unittest.TestCase):
    def test_no_half_empty_page_between_two_text_pages(self):
        doc = fitz.open()
        for n, lines in enumerate((24, 3)):
            pg = doc.new_page()
            for k in range(lines):
                pg.insert_text((50, 60 + 28 * k), "小熊走在長長的路上，看見一朵美麗的花。", fontname="china-t", fontsize=14)
        with tempfile.TemporaryDirectory() as d:
            src, out = os.path.join(d, "in.pdf"), os.path.join(d, "out.pdf")
            doc.save(src)
            r = convert_pdf(src, out, mode="reflow")
            with fitz.open(out) as o:
                last_y = [max(b[3] for b in p.get_text("blocks")) for p in o]
        self.assertEqual(r["output_pages"], len(last_y))
        # every output page except the last one is filled almost to the bottom
        self.assertTrue(all(y > 600 for y in last_y[:-1]), last_y)


if __name__ == "__main__":
    unittest.main()
