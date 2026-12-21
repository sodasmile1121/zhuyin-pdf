"""設定。全部來自環境變數（金鑰、密碼不得寫在程式碼裡），並有適合本機開發的預設值。"""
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
    busy_wait_sec: float = 5.0                       # 同時轉換已滿時最多等這麼久，等不到就回 503
    result_ttl_hours: int = field(default_factory=lambda: _int("ZHUYIN_RESULT_TTL_HOURS", 24))
    storage_dir: str = field(default_factory=lambda: os.environ.get(
        "ZHUYIN_STORAGE_DIR", os.path.join(tempfile.gettempdir(), "zhuyin_results")))
    daily_limit_per_ip: int = field(default_factory=lambda: _int("ZHUYIN_DAILY_LIMIT_PER_IP", 0))   # 0 = 不限制（本機）
    daily_limit_global: int = field(default_factory=lambda: _int("ZHUYIN_DAILY_LIMIT_GLOBAL", 0))   # 0 = 不限制
    # 意見回饋：每筆寫成一行 JSON（本機存檔；上雲後同時進結構化日誌，由 Cloud Logging 收集）
    feedback_file: str = field(default_factory=lambda: os.environ.get(
        "ZHUYIN_FEEDBACK_FILE", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "feedback", "feedback.jsonl")))
    feedback_daily_limit_per_ip: int = field(default_factory=lambda: _int("ZHUYIN_FEEDBACK_DAILY_LIMIT_PER_IP", 10))
    feedback_daily_limit_global: int = field(default_factory=lambda: _int("ZHUYIN_FEEDBACK_DAILY_LIMIT_GLOBAL", 300))
    trust_proxy_header: bool = field(default_factory=lambda: os.environ.get("ZHUYIN_TRUST_PROXY", "") == "1")
    ip_secret: str = field(default_factory=lambda: os.environ.get("ZHUYIN_IP_SECRET", "") or os.urandom(16).hex())
    # 子行程啟動方式：Linux 用 fork（快）；其他平台用 spawn
    mp_start: str = field(default_factory=lambda: os.environ.get(
        "ZHUYIN_MP_START", "fork" if sys.platform.startswith("linux") else "spawn"))

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024
