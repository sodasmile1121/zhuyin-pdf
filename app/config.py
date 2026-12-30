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
    busy_wait_sec: float = 30.0                      # When all conversion slots are busy, wait at most this long, then answer 503 (5 s turned users away on the first busy day, 2026-12-29)
    # results last 50 minutes and are purged every 10, so none is kept past an hour: the site says 「1 小時內自動刪除」
    # (author's choice 2026-12-30; was 24 hours)
    result_ttl_minutes: int = field(default_factory=lambda: _int("ZHUYIN_RESULT_TTL_MINUTES", 50))
    storage_dir: str = field(default_factory=lambda: os.environ.get(
        "ZHUYIN_STORAGE_DIR", os.path.join(tempfile.gettempdir(), "zhuyin_results")))
    daily_limit_per_ip: int = field(default_factory=lambda: _int("ZHUYIN_DAILY_LIMIT_PER_IP", 0))   # 0 = no limit (local)
    daily_limit_global: int = field(default_factory=lambda: _int("ZHUYIN_DAILY_LIMIT_GLOBAL", 0))   # 0 = no limit
    # Feedback: one JSON line per entry (a local file; in the cloud it also goes to the structured log, collected by Cloud Logging)
    feedback_file: str = field(default_factory=lambda: os.environ.get(
        "ZHUYIN_FEEDBACK_FILE", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "feedback", "feedback.jsonl")))
    feedback_daily_limit_per_ip: int = field(default_factory=lambda: _int("ZHUYIN_FEEDBACK_DAILY_LIMIT_PER_IP", 10))
    feedback_daily_limit_global: int = field(default_factory=lambda: _int("ZHUYIN_FEEDBACK_DAILY_LIMIT_GLOBAL", 300))
    # Where results live: "local" (a folder) or "gcs" (a private Cloud Storage bucket)
    storage_backend: str = field(default_factory=lambda: os.environ.get("ZHUYIN_STORAGE_BACKEND", "local"))
    gcs_bucket: str = field(default_factory=lambda: os.environ.get("ZHUYIN_GCS_BUCKET", ""))
    # Where daily counters live: "memory" (one process only; local dev) or "firestore" (shared by all instances)
    limiter_backend: str = field(default_factory=lambda: os.environ.get("ZHUYIN_LIMITER_BACKEND", "memory"))
    # Bearer token for POST /internal/purge (called hourly by Cloud Scheduler); the endpoint is disabled when empty
    purge_token: str = field(default_factory=lambda: os.environ.get("ZHUYIN_PURGE_TOKEN", "").strip())
    # Optional. The contact page has a form, so an address is shown there only when this is set (never hard-coded)
    contact_email: str = field(default_factory=lambda: os.environ.get("ZHUYIN_CONTACT_EMAIL", ""))
    # Optional. The operator's name shown on the terms page; supplied by the operator, never hard-coded in the (public) repo
    operator_name: str = field(default_factory=lambda: os.environ.get("ZHUYIN_OPERATOR_NAME", "").strip())
    source_url: str = field(default_factory=lambda: os.environ.get("ZHUYIN_SOURCE_URL", "https://github.com/sodasmile1121/zhuyin-pdf"))
    # Umami Cloud website ID (a UUID). When empty, no analytics script is loaded at all.
    umami_website_id: str = field(default_factory=lambda: os.environ.get("ZHUYIN_UMAMI_WEBSITE_ID", "").strip())
    # Scanned pages: "vision" (Google Cloud Vision reads their text) or "off" (scans are refused as before)
    ocr_backend: str = field(default_factory=lambda: os.environ.get("ZHUYIN_OCR", "off").strip())
    # Site-wide pages a month sent to the recognition service (Cloud Vision: the first 1000 a month are free)
    ocr_monthly_pages: int = field(default_factory=lambda: _int("ZHUYIN_OCR_MONTHLY_PAGES", 950))
    # Locally, a person's gcloud login needs a project to bill the recognition to; on Cloud Run the service account's own project is used
    gcp_project: str = field(default_factory=lambda: os.environ.get("ZHUYIN_GCP_PROJECT", "").strip())
    # Local development only: a command printing an access token for the recognition service (e.g. "gcloud auth print-access-token")
    ocr_token_cmd: str = field(default_factory=lambda: os.environ.get("ZHUYIN_OCR_TOKEN_CMD", "").strip())
    production: bool = field(default_factory=lambda: os.environ.get("ZHUYIN_ENV", "") == "production")
    trust_proxy_header: bool = field(default_factory=lambda: os.environ.get("ZHUYIN_TRUST_PROXY", "") == "1")
    ip_secret: str = field(default_factory=lambda: os.environ.get("ZHUYIN_IP_SECRET", "").strip() or os.urandom(16).hex())
    # Subprocess start method: fork on Linux (fast); spawn elsewhere
    mp_start: str = field(default_factory=lambda: os.environ.get(
        "ZHUYIN_MP_START", "fork" if sys.platform.startswith("linux") else "spawn"))

    def check_production(self) -> None:
        """Refuse to start in production with settings that would silently break cost or privacy protections."""
        if not self.production:
            return
        problems = []
        if not os.environ.get("ZHUYIN_IP_SECRET", "").strip():
            problems.append("ZHUYIN_IP_SECRET is not set (every instance would hash IPs differently)")
        if self.storage_backend != "gcs" or not self.gcs_bucket:
            problems.append("ZHUYIN_STORAGE_BACKEND=gcs and ZHUYIN_GCS_BUCKET are required (local disk is ephemeral)")
        if self.limiter_backend != "firestore":
            problems.append("ZHUYIN_LIMITER_BACKEND=firestore is required (in-memory counters are per instance)")
        if not self.daily_limit_per_ip or not self.daily_limit_global:
            problems.append("ZHUYIN_DAILY_LIMIT_PER_IP and ZHUYIN_DAILY_LIMIT_GLOBAL must be non-zero")
        if self.ocr_backend not in ("off", "vision"):
            problems.append("ZHUYIN_OCR must be 'off' or 'vision'")
        if self.ocr_token_cmd:
            problems.append("ZHUYIN_OCR_TOKEN_CMD is for local development only (Cloud Run uses its service account)")
        if self.ocr_backend == "vision" and self.ocr_monthly_pages <= 0:
            problems.append("ZHUYIN_OCR_MONTHLY_PAGES must be positive when ZHUYIN_OCR=vision (it caps the cost)")
        if not self.trust_proxy_header:
            problems.append("ZHUYIN_TRUST_PROXY=1 is required (otherwise every visitor shares the proxy's IP and the per-IP limit)")
        if problems:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024
