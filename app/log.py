"""Structured logging: one JSON line per conversion to stdout (Cloud Run collects it into Cloud Logging automatically).
Filenames, file contents and IPs are never logged."""
import json
import sys
import time


def log_event(severity: str = "INFO", **fields) -> None:
    record = {"severity": severity, "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    record.update(fields)
    sys.stdout.write(json.dumps(record, ensure_ascii=False) + "\n")
    sys.stdout.flush()
