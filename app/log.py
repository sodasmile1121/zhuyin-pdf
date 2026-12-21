"""結構化日誌：每次轉換一行 JSON 寫到 stdout（Cloud Run 會自動收進 Cloud Logging）。
不記錄檔名、檔案內容、IP。"""
import json
import sys
import time


def log_event(severity: str = "INFO", **fields) -> None:
    record = {"severity": severity, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    record.update(fields)
    sys.stdout.write(json.dumps(record, ensure_ascii=False) + "\n")
    sys.stdout.flush()
