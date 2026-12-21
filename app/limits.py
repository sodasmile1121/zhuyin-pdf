"""每個 IP 每日轉換次數限制 + 全站每日上限。
第 1 階段：記憶體版（只在單一行程內有效，僅供本機開發與測試）。
第 4 階段會換成 Firestore（介面不變）；計數的鍵是「HMAC(密鑰, 日期|IP)」，不存明文 IP。"""
import hashlib
import hmac
import threading
from datetime import datetime, timedelta, timezone

TAIPEI = timezone(timedelta(hours=8))   # 臺灣沒有日光節約時間


class RateLimited(Exception):
    def __init__(self, scope: str, resets_at: datetime):
        self.scope = scope            # "ip" 或 "global"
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
        """扣一次額度；超過就丟出 RateLimited。"""
        if not self.per_ip and not self.global_limit:
            return
        day, resets_at = _today()
        with self._lock:
            for k in [k for k in self._counts if not k.startswith(day)]:     # 清掉昨天以前的
                del self._counts[k]
            gk, ik = f"{day}:global", f"{day}:{self._key(ip, day)}"
            if self.global_limit and self._counts.get(gk, 0) >= self.global_limit:
                raise RateLimited("global", resets_at)
            if self.per_ip and self._counts.get(ik, 0) >= self.per_ip:
                raise RateLimited("ip", resets_at)
            self._counts[gk] = self._counts.get(gk, 0) + 1
            self._counts[ik] = self._counts.get(ik, 0) + 1
