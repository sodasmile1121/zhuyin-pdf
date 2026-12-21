#!/usr/bin/env python3
"""把使用者回饋（feedback/feedback.jsonl）整理成好讀的清單。用法：.venv/bin/python scripts/show_feedback.py [檔案路徑]
上雲之後回饋會進 Cloud Logging（結構化日誌 event=feedback），到 Logs Explorer 用 jsonPayload.event="feedback" 查。"""
import json, sys
from pathlib import Path

path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "feedback" / "feedback.jsonl"
KINDS = {"zhuyin": "注音有錯", "problem": "遇到問題", "feature": "想要的功能", "other": "其他"}
if not path.exists():
    sys.exit(f"還沒有回饋（找不到 {path}）")
rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
for i, r in enumerate(rows, 1):
    print(f"--- #{i}  {r['time']}  [{KINDS.get(r['kind'], r['kind'])}]")
    if r.get("word"):
        print(f"字詞：{r['word']}　→　認為正確的讀音：{r.get('reading') or '（沒寫）'}")
    if r["message"]:
        print(r["message"])
    extra = [f"聯絡：{r['contact']}" if r.get("contact") else "", f"錯誤代碼：{r['error_code']}" if r.get("error_code") else "",
             f"請求編號：{r['request_id']}（日誌用 jsonPayload.request_id 查）" if r.get("request_id") else "", f"瀏覽器：{r['ua']}" if r.get("ua") else ""]
    print("  " + "｜".join(x for x in extra if x) if any(extra) else "")
print(f"\n共 {len(rows)} 筆")
