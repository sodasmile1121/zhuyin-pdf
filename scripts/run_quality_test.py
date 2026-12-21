#!/usr/bin/env python3
"""本機品質評估腳本。

用法（在 repo 根目錄）：
    .venv/bin/python scripts/run_quality_test.py

輸入：eval/（原創測試集，納入版本控制：02~06 與 06_polyphone_answer_key.csv）
      與 test_pdfs/（有版權的讀物，絕不 commit：01）。test_pdfs/ 不存在或沒有檔案時就略過。
輸出（全在 test_output/）：
    <原檔名>.pdf              加注音版本
    polyphone_report.csv      破音字報告
    run_summary.csv           每份 PDF 的執行紀錄
    accuracy_errors.csv       06 答錯清單
    summary.md                人看的摘要（含準確率、特殊情況）
"""
import csv
import json
import io
import re
import sys
import time
import traceback
import unicodedata
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fitz  # noqa: E402
from pypinyin import pinyin, Style  # noqa: E402

from zhuyin.pipeline import convert_pdf  # noqa: E402
from zhuyin.nlp_service import get_pinyin  # noqa: E402
from zhuyin.pdf_service import extract_text_from_pdf, clean_text  # noqa: E402

EVAL_DIR = ROOT / "eval"
TEST_DIR = ROOT / "test_pdfs"
PRIVATE_DIR = ROOT / "eval_private"   # 最終驗證集（09）放這裡：不進 git，也不公開
OUT_DIR = ROOT / "test_output"
ANSWER_KEY_CANDIDATES = [EVAL_DIR / "06_polyphone_answer_key.csv"]


def all_pdfs():
    """eval/ 與 test_pdfs/ 裡所有 PDF，依檔名排序（test_pdfs/ 不存在就略過）。"""
    return sorted([p for d in (EVAL_DIR, PRIVATE_DIR, TEST_DIR) if d.is_dir() for p in d.glob("*.pdf")],
                  key=lambda p: p.name)


def find_pdf(name):
    for d in (EVAL_DIR, PRIVATE_DIR, TEST_DIR):
        if (d / name).exists():
            return d / name
    return None
CONTEXT = 5
BOPOMOFO_RE = re.compile(r"[㄀-ㄯㆠ-ㆿˇˊˋ˙]")


def is_cjk(ch):
    return 0x4E00 <= ord(ch) <= 0x9FFF


def norm_zy(s):
    """pypinyin 輕聲寫成 ㄌㄜ˙，答案表寫成 ˙ㄌㄜ；統一成 ˙ 在前。"""
    s = s.strip()
    if s.endswith("˙"):
        s = "˙" + s[:-1]
    return s


# ---------- 1 + 3：批次轉換與執行紀錄 ----------
def convert(pdf_path: Path, pages=None):
    rec = {"file": pdf_path.name, "success": False, "reason": "", "pages": 0,
           "total_sec": 0.0, "sec_per_page": 0.0, "output": ""}
    try:
        with fitz.open(pdf_path) as d:
            rec["pages"] = len(d)
            if d.is_encrypted:
                rec["reason"] = "encrypted"
                return rec
    except Exception as e:
        rec["reason"] = f"cannot open as PDF: {e}"
        return rec

    suffix = "" if not pages else "_p" + re.sub(r"[^0-9A-Za-z]+", "_", pages).strip("_")
    out_path = OUT_DIR / (pdf_path.stem + suffix + ".pdf")
    if out_path.exists():
        out_path.unlink()
    start = time.perf_counter()
    log = io.StringIO()
    try:
        # 與 worker.run_translation_pipeline 相同
        with redirect_stdout(log):
            convert_pdf(str(pdf_path), str(out_path), pages=pages)
        rec["total_sec"] = time.perf_counter() - start
        rec["sec_per_page"] = rec["total_sec"] / max(rec["pages"], 1)
        if not out_path.exists():
            rec["reason"] = ("worker 回報 success 但沒有產生輸出檔（生成器遇到空內容直接 return，"
                             "log: " + log.getvalue().strip().replace("\n", " ") + "）")
        else:
            rec["success"] = True
            rec["output"] = str(out_path.relative_to(ROOT))
    except Exception as e:
        rec["total_sec"] = time.perf_counter() - start
        rec["sec_per_page"] = rec["total_sec"] / max(rec["pages"], 1)
        rec["reason"] = f"{type(e).__name__}: {e}"
        traceback.print_exc()
    return rec


# ---------- 2：破音字報告 ----------
def polyphone_rows(pdf_path: Path):
    """用 pypinyin(heteronym=True) 判斷破音字：該字有 2 種以上讀音即列出。
    系統選的讀音取自 worker 的 get_pinyin（與輸出 PDF 完全一致）。"""
    pages = extract_text_from_pdf(str(pdf_path))
    zy_pages = get_pinyin(pages)
    rows = []
    for pno, (text, items) in enumerate(zip(pages, zy_pages), start=1):
        for i, it in enumerate(items):
            if not it["zy"]:
                continue
            readings = pinyin(it["char"], style=Style.BOPOMOFO, heteronym=True, errors="ignore")
            readings = readings[0] if readings else []
            if len(set(readings)) < 2:
                continue
            ctx = f"{text[max(0, i - CONTEXT):i]}[{it['char']}]{text[i + 1:i + 1 + CONTEXT]}"
            rows.append([pdf_path.name, pno, it["char"], it["zy"], " / ".join(readings), ctx])
    return rows


# ---------- 4：準確率 ----------
# 準確率資料集：06、07、08 都是開發集（可以拿來找問題、設計規則）；09 是最終驗證集（只量一次，不可針對它加規則）
DATASETS = [
    ("06 開發集", "06_polyphone_test.pdf", "06_polyphone_answer_key.csv"),
    ("07 開發集", "07_polyphone_holdout.pdf", "07_polyphone_holdout_answer_key.csv"),
    ("08 開發集", "08_polyphone_dev2.pdf", "08_polyphone_dev2_answer_key.csv"),
]
# 09 是最終驗證集：只量一次，所以不放在預設清單裡，要加 --final 才會量
FINAL_DATASET = ("09 最終驗證集", "09_polyphone_final.pdf", "09_polyphone_final_answer_key.csv")


def load_key(name="06_polyphone_answer_key.csv"):
    p = next((d / name for d in (EVAL_DIR, PRIVATE_DIR) if (d / name).exists()), EVAL_DIR / name)
    if not p.exists():
        raise FileNotFoundError(f"找不到 {name}")
    with open(p, encoding="utf-8-sig", newline="") as f:
        return p, list(csv.DictReader(f))


def locate_target(sentence, word, target, label):
    """回傳目標字在 sentence 中的 index。處理「數數（第一字）」這類標註。"""
    nth = 0
    m = re.match(r"^(.*?)（(.*?)）$", word)          # 詞後面的括號註記，例如「數數（第二字）」「垃圾（垃）」
    if m:
        word = m.group(1)
        mm = re.match(r"第(.)字", m.group(2))
        if mm:
            nth = {"一": 0, "二": 1}.get(mm.group(1), 0)
    w_at = sentence.find(word)
    if w_at < 0:
        return None
    hits = [i for i, c in enumerate(word) if c == target]
    if not hits:
        return None
    return w_at + hits[min(nth, len(hits) - 1)]


def accuracy(pdf_path: Path, key_name: str = "06_polyphone_answer_key.csv"):
    key_path, key = load_key(key_name)
    pages = extract_text_from_pdf(str(pdf_path))
    zy_pages = get_pinyin(pages)
    flat_text = "".join(pages)
    flat_items = [it for p in zy_pages for it in p]
    assert len(flat_text) == len(flat_items)

    correct, wrong, unmatched, detail = 0, [], [], []
    for row in key:
        sent = clean_text(row["句子"])  # 與 worker 相同的正規化（保留全形標點）
        s_at = flat_text.find(sent)
        if s_at < 0:
            unmatched.append((row, "句子在 PDF 文字中找不到"))
            continue
        t_at = locate_target(sent, row["詞"], row["目標字"], row)
        if t_at is None:
            unmatched.append((row, "詞/目標字在句子中找不到"))
            continue
        item = flat_items[s_at + t_at]
        if item["char"] != row["目標字"]:
            unmatched.append((row, f"對位錯誤：取到「{item['char']}」"))
            continue
        got = norm_zy(item["zy"])
        accepted = {norm_zy(row["正確讀音"])}
        for alt in re.split(r"[、,，;；/\s]+", row.get("可接受讀音", "") or ""):   # 07 起新增的「可接受讀音」欄
            if alt:
                accepted.add(norm_zy(alt))
        if "亦可接受" in row["備註"]:
            # 備註例：「臺灣教科書慣用ㄏㄢˋ；讀ㄏㄜˊ亦可接受」→ 取「讀…亦可接受」之間的注音
            m = re.search(r"讀([ㄅ-ㄩ˙ˊˇˋ]+)亦可接受", row["備註"])
            if m:
                accepted.add(norm_zy(m.group(1)))
        if got in accepted:
            correct += 1
        else:
            wrong.append([row["句號"], row["詞"], row["目標字"], row["正確讀音"], item["zy"], row["備註"]])
        detail.append({"句號": row["句號"], "詞": row["詞"], "目標字": row["目標字"], "系統": item["zy"], "對": got in accepted})
    return key_path, len(key), correct, wrong, unmatched, detail


def classify_error(target, note):
    """把答錯的字粗分成：助詞（得、地）／變調（一、不）／臺灣讀音／其他。其他再人工細看。"""
    if target in "得地":
        return "助詞（得、地）"
    if target in "一不":
        return "變調"
    if "臺灣" in note:
        return "臺灣讀音"
    return "其他"


# ---------- 5：特殊情況 ----------
def check_scanned(rec):
    pdf = find_pdf("05_scanned.pdf")
    if not pdf:
        return "（找不到 05_scanned.pdf）"
    with fitz.open(pdf) as d:
        chars = sum(len(p.get_text().strip()) for p in d)
        imgs = sum(len(p.get_images()) for p in d)
    lines = [f"- 輸入：{rec['pages']} 頁，文字層字元數 = {chars}，圖片數 = {imgs}",
             f"- 轉換結果 success={rec['success']}，輸出檔存在={bool(rec['output'])}",
             f"- 訊息/原因：{rec['reason'] or '（無）'}"]
    return "\n".join(lines)


def check_worksheet():
    pdf = find_pdf("04_worksheet.pdf")
    out = OUT_DIR / "04_worksheet.pdf"
    if not pdf:
        return "（找不到 04_worksheet.pdf）"
    pages = extract_text_from_pdf(str(pdf))
    in_text = "".join(pages)
    in_bpmf = BOPOMOFO_RE.findall(in_text)
    lines = [f"- 輸入文字層：共 {len(in_text)} 字元，其中注音符號/聲調 {len(in_bpmf)} 個"]
    # 找出「漢字+注音」樣式
    ex = re.findall(r"[一-鿿][㄀-ㄯˇˊˋ˙]+", in_text)[:8]
    lines.append(f"- 輸入中「漢字緊接注音」的例子：{ex}")
    if not out.exists():
        lines.append("- 輸出檔不存在，無法檢查")
        return "\n".join(lines)
    with fitz.open(out) as d:
        out_text = "".join(p.get_text() for p in d)
        out_bpmf = BOPOMOFO_RE.findall(out_text)
        fonts = {}
        for p in d:
            for b in p.get_text("dict")["blocks"]:
                for l in b.get("lines", []):
                    for s in l["spans"]:
                        if re.search(r"[ㄅ-ㄩ]", s["text"]):
                            fonts[s["font"]] = fonts.get(s["font"], 0) + 1
    lines.append(f"- 輸出文字層中的注音符號/聲調 {len(out_bpmf)} 個（輸入 {len(in_bpmf)} 個；"
                 f"差額 = 系統新加的注音）")
    lines.append(f"- 含注音符號的文字 span 所用字型：{fonts or '無'}")
    # 原有注音是否被當成一般字處理
    sample = [it for it in get_pinyin(pages)[0] if BOPOMOFO_RE.match(it["char"])][:5]
    lines.append(f"- 原有注音符號在 get_pinyin 的結果（char→zy）：{[(s['char'], s['zy']) for s in sample]}")
    lines.append("- 目視確認請看 _check_04_worksheet_out.png：原有注音符號應正常顯示（不是 ■）；有框線的表格整塊保留成圖片")
    return "\n".join(lines)


def render_check_pngs():
    """把 04 的輸入/輸出第一頁轉成 PNG，方便人工看。"""
    for name in ("04_worksheet",):
        for tag, path in (("in", find_pdf(f"{name}.pdf") or Path("/nonexistent")), ("out", OUT_DIR / f"{name}.pdf")):
            if path.exists():
                with fitz.open(path) as d:
                    d[0].get_pixmap(dpi=80).save(str(OUT_DIR / f"_check_{name}_{tag}.png"))


def main():
    """用法：run_quality_test.py [--only 檔名.pdf] [--pages "1-3, 10"]
    指定 --only / --pages 時只轉換、不產生報告與準確率（用來驗證頁數選擇）。"""
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="只處理這個檔名（在 eval/ 或 test_pdfs/ 裡）")
    ap.add_argument("--pages", help="要轉換的原 PDF 頁碼，例如 \"1-5, 8, 10-12\"")
    ap.add_argument("--final", action="store_true", help="同時量最終驗證集（09）。只量一次！不要為了它調規則")
    args = ap.parse_args()
    OUT_DIR.mkdir(exist_ok=True)
    if args.only or args.pages:
        for p in ([find_pdf(args.only)] if args.only else all_pdfs()):
            r = convert(p, args.pages)
            print(f"{p.name}: {'成功' if r['success'] else '失敗'} 輸出={r['output']} {r['reason']}")
        return
    pdfs = all_pdfs()
    if not pdfs:
        sys.exit("eval/ 和 test_pdfs/ 都沒有 PDF")

    records = []
    for p in pdfs:
        print(f"轉換 {p.name} ...", flush=True)
        records.append(convert(p))

    with open(OUT_DIR / "run_summary.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["檔名", "是否成功", "失敗原因", "頁數", "總處理秒數", "平均每頁秒數", "輸出檔"])
        for r in records:
            w.writerow([r["file"], "成功" if r["success"] else "失敗", r["reason"], r["pages"],
                        f"{r['total_sec']:.2f}", f"{r['sec_per_page']:.2f}", r["output"]])

    poly = []
    for p in pdfs:
        try:
            poly += polyphone_rows(p)
        except Exception as e:
            print(f"破音字報告跳過 {p.name}: {e}")
    with open(OUT_DIR / "polyphone_report.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["檔名", "頁碼", "字", "系統選的讀音", "所有可能讀音", "上下文(前後各5字,[ ]為該字)"])
        w.writerows(poly)

    results = {}
    for label, pdf_name, key_name in DATASETS + ([FINAL_DATASET] if args.final else []):
        pdf = find_pdf(pdf_name)
        if not pdf:
            continue
        key_path, total, correct, wrong, unmatched, detail = accuracy(pdf, key_name)
        results[label] = (pdf_name, key_path, total, correct, wrong, unmatched)
        tag = label[:2]
        with open(OUT_DIR / f"accuracy_errors_{tag}.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["句號", "詞", "目標字", "正確讀音", "系統給的讀音", "備註", "類別"])
            w.writerows([r + [classify_error(r[2], r[5])] for r in wrong])
        (OUT_DIR / f"accuracy_detail_{tag}.json").write_text(json.dumps(detail, ensure_ascii=False, indent=1), encoding="utf-8")

    render_check_pngs()
    by_name = {r["file"]: r for r in records}
    md = ["# 測試摘要\n", "## 各檔案結果\n",
          "| 檔名 | 結果 | 頁數 | 總秒數 | 每頁秒數 | 備註 |", "|---|---|---|---|---|---|"]
    for r in records:
        md.append(f"| {r['file']} | {'成功' if r['success'] else '失敗'} | {r['pages']} | "
                  f"{r['total_sec']:.2f} | {r['sec_per_page']:.2f} | {r['reason']} |")
    for label in sorted(results, reverse=True):          # 07 驗證集在前：回報準確率以 07 為準
        pdf_name, key_path, total, correct, wrong, unmatched = results[label]
        md.append(f"\n## 準確率：{label}（{pdf_name}，答案表：{key_path.relative_to(ROOT)}）\n")
        md.append(f"- 答對 {correct} / {total} = **{correct / total:.1%}**（以答案表列數為分母；對位失敗 {len(unmatched)} 筆算答錯）")
        for row, why in unmatched:
            md.append(f"  - 對位失敗：句{row['句號']} {row['詞']}：{why}")
        md.append("\n答錯清單：\n")
        md.append("| 句號 | 詞 | 正確讀音 | 系統給的讀音 | 類別 |\n|---|---|---|---|---|")
        for sn, word, tchar, right, got, note in wrong:
            md.append(f"| {sn} | {word} | {right} | {got} | {classify_error(tchar, note)} |")
    md.append("\n## 特殊情況：05_scanned.pdf（掃描檔）\n")
    md.append(check_scanned(by_name.get("05_scanned.pdf", {"pages": 0, "success": False, "output": "", "reason": ""})))
    md.append("\n## 特殊情況：04_worksheet.pdf（原本就有注音）\n")
    md.append(check_worksheet())
    md.append(f"\n## 破音字報告\n\n共 {len(poly)} 列，見 polyphone_report.csv")
    (OUT_DIR / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
