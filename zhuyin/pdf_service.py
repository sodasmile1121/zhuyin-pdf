import os
import re
import unicodedata
import fitz
from typing import List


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
