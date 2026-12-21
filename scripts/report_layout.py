#!/usr/bin/env python3
"""列出每個來源頁被判斷成一般頁／跨頁、各輸出幾頁，並檢查 01 的閱讀順序。
用法（在 repo 根目錄）：.venv/bin/python scripts/report_layout.py [檔名.pdf]"""
import collections, re, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fitz
from scripts.run_quality_test import find_pdf
from zhuyin.document_extractor import extract_document
from zhuyin.layout import Typesetter
from zhuyin.nlp_service import get_pinyin
from zhuyin.zhuyin_painter import StackedZhuyinPainter

name = sys.argv[1] if len(sys.argv) > 1 else "01_storyhasdrawings.pdf"
log = []
pcs = extract_document(str(find_pdf(name)), log)
TMP = str(Path(tempfile.mkdtemp()) / "report.pdf")
counts = Typesetter(StackedZhuyinPainter(), lambda t: get_pinyin([t])[0]).render(pcs, TMP)
by = collections.OrderedDict()
for pc, n in zip(pcs, counts):
    by.setdefault(pc.src_no, []).append((pc.kind, n, len(pc.images), len(pc.texts)))
print("來源頁 → 判斷 / 輸出頁數 / 圖片數 / 文字區塊數")
for k, v in by.items():
    print(f"  {k:>2}: " + "；".join(f"{kind} {n}頁 圖{im} 文{tx}" for kind, n, im, tx in v))
print("輸出總頁數", sum(counts))
print("保底區域（當成圖片保留原樣）：", len(log))
for r in log:
    print(f"  來源頁{r['src_no']} [{r['reason']}] bbox={r['bbox']} 在圖內={r['inside_image']} 文字={r['text'][:30]!r}")
d = fitz.open(TMP)
txt = "".join(re.sub(r"[ㄅ-ㄩˊˇˋ˙ \n]", "", p.get_text()) for p in d)
def pos(s): return txt.find(s)
if name.startswith("01"):
    for a, b in (("明天就要開學了", "媽媽聽了，要他們別難過"), ("我國於民國103年", "讓孩子們瞭解對於")):
        print(f"順序檢查：「{a}」@{pos(a)} 在「{b}」@{pos(b)} 之前 →", 0 <= pos(a) < pos(b))
