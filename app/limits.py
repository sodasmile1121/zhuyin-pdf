"""Per-IP daily conversion limit plus a site-wide daily cap.
Phase 1: in-memory version (valid within a single process only; for local development and tests).
Phase 4 swaps in Firestore (same interface); the counter key is HMAC(secret, date|IP), so no plaintext IP is stored."""
import hashlib
import hmac
import threading
from datetime import datetime, timedelta, timezone

TAIPEI = timezone(timedelta(hours=8))   # Taiwan has no daylight saving time


class RateLimited(Exception):
    def __init__(self, scope: str, resets_at: datetime):
        self.scope = scope            # "ip" or "global"
        self.resets_at = resets_at


def _today():
    now = datetime.now(TAIPEI)
    return now.strftime("%Y%m%d"), (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


class InMemoryLimiter:
    def __init__(self, per_ip: int, global_limit: int, secret: str):
        self.per_ip, self.global_limit, self.secret = per_ip, global_limit, secret.encode()
        self._counts = {}
        self._lock = threading.Lock()

    def _key(self, ip: str, day: str) -> str:
        return hmac.new(self.secret, f"{day}|{ip}".encode(), hashlib.sha256).hexdigest()[:32]

    def consume(self, ip: str) -> None:
        """Spend one unit of quota; raise RateLimited when over the limit."""
        if not self.per_ip and not self.global_limit:
            return
        day, resets_at = _today()
        with self._lock:
            for k in [k for k in self._counts if not k.startswith(day)]:     # drop entries from earlier days
                del self._counts[k]
            gk, ik = f"{day}:global", f"{day}:{self._key(ip, day)}"
            if self.global_limit and self._counts.get(gk, 0) >= self.global_limit:
                raise RateLimited("global", resets_at)
            if self.per_ip and self._counts.get(ik, 0) >= self.per_ip:
                raise RateLimited("ip", resets_at)
            self._counts[gk] = self._counts.get(gk, 0) + 1
            self._counts[ik] = self._counts.get(ik, 0) + 1
