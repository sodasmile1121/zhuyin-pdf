"""Settings. Everything comes from environment variables (no keys or passwords in code), with defaults suited to local development."""
import os
import sys
import tempfile
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass
class Settings:
    max_file_mb: int = field(default_factory=lambda: _int("ZHUYIN_MAX_FILE_MB", 20))
    convert_timeout_sec: float = field(default_factory=lambda: float(os.environ.get("ZHUYIN_CONVERT_TIMEOUT_SEC", 90)))
    validate_timeout_sec: float = 20.0
    concurrency: int = field(default_factory=lambda: _int("ZHUYIN_CONCURRENCY", 2))
    busy_wait_sec: float = 5.0                       # When all conversion slots are busy, wait at most this long, then answer 503
    result_ttl_hours: int = field(default_factory=lambda: _int("ZHUYIN_RESULT_TTL_HOURS", 24))
    storage_dir: str = field(default_factory=lambda: os.environ.get(
        "ZHUYIN_STORAGE_DIR", os.path.join(tempfile.gettempdir(), "zhuyin_results")))
    daily_limit_per_ip: int = field(default_factory=lambda: _int("ZHUYIN_DAILY_LIMIT_PER_IP", 0))   # 0 = no limit (local)
    daily_limit_global: int = field(default_factory=lambda: _int("ZHUYIN_DAILY_LIMIT_GLOBAL", 0))   # 0 = no limit
    # Feedback: one JSON line per entry (a local file; in the cloud it also goes to the structured log, collected by Cloud Logging)
    feedback_file: str = field(default_factory=lambda: os.environ.get(
        "ZHUYIN_FEEDBACK_FILE", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "feedback", "feedback.jsonl")))
    feedback_daily_limit_per_ip: int = field(default_factory=lambda: _int("ZHUYIN_FEEDBACK_DAILY_LIMIT_PER_IP", 10))
    feedback_daily_limit_global: int = field(default_factory=lambda: _int("ZHUYIN_FEEDBACK_DAILY_LIMIT_GLOBAL", 300))
    trust_proxy_header: bool = field(default_factory=lambda: os.environ.get("ZHUYIN_TRUST_PROXY", "") == "1")
    ip_secret: str = field(default_factory=lambda: os.environ.get("ZHUYIN_IP_SECRET", "") or os.urandom(16).hex())
    # Subprocess start method: fork on Linux (fast); spawn elsewhere
    mp_start: str = field(default_factory=lambda: os.environ.get(
        "ZHUYIN_MP_START", "fork" if sys.platform.startswith("linux") else "spawn"))

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024
