#!/usr/bin/env python3
"""Show user feedback (feedback/feedback.jsonl) as a readable list. Usage: .venv/bin/python scripts/show_feedback.py [path]
In the cloud, feedback goes to Cloud Logging (structured log, event=feedback); query it in Logs Explorer with jsonPayload.event="feedback"."""
import json, sys
from pathlib import Path

path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "feedback" / "feedback.jsonl"
KINDS = {"zhuyin": "wrong zhuyin", "problem": "problem", "feature": "feature request", "other": "other"}
if not path.exists():
    sys.exit(f"No feedback yet ({path} not found)")
rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
for i, r in enumerate(rows, 1):
    print(f"--- #{i}  {r['time']}  [{KINDS.get(r['kind'], r['kind'])}]")
    if r.get("word"):
        print(f"Word: {r['word']}  ->  reading the user considers correct: {r.get('reading') or '(not given)'}")
    if r["message"]:
        print(r["message"])
    extra = [f"Contact: {r['contact']}" if r.get("contact") else "", f"Error code: {r['error_code']}" if r.get("error_code") else "",
             f"Request ID: {r['request_id']} (query logs with jsonPayload.request_id)" if r.get("request_id") else "", f"Browser: {r['ua']}" if r.get("ua") else ""]
    print("  " + " | ".join(x for x in extra if x) if any(extra) else "")
print(f"\n{len(rows)} entries")
