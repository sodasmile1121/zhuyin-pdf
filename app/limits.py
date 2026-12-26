"""Per-IP daily conversion limit plus a site-wide daily cap.
InMemoryLimiter is valid within a single process only (local development and tests).
FirestoreLimiter is shared by all instances (production). In both, the counter key is HMAC(secret, date|IP), so no plaintext IP is stored."""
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

    def refund(self, ip: str) -> None:
        """Give back one unit (used when the request turned out not to be a real conversion, e.g. a scanned PDF)."""
        if not self.per_ip and not self.global_limit:
            return
        day, _ = _today()
        with self._lock:
            for k in (f"{day}:global", f"{day}:{self._key(ip, day)}"):
                if self._counts.get(k, 0) > 0:
                    self._counts[k] -= 1


class FirestoreLimiter:
    """Same interface as InMemoryLimiter, but counters live in Firestore so every Cloud Run instance sees them.

    One document per (scope, day, IP-hash) plus one per (scope, day) for the site-wide cap. Each document carries an
    `expires_at` field; add a Firestore TTL policy on that field so old counters delete themselves.
    The check and the increment happen in one transaction, so concurrent requests cannot slip past the limit.
    """

    COLLECTION = "ratelimits"

    def __init__(self, per_ip: int, global_limit: int, secret: str, scope: str, client=None):
        if client is None:
            from google.cloud import firestore         # imported lazily: not needed for local development
            client = firestore.Client()
        from google.cloud import firestore as _fs
        self.db = client
        self.per_ip, self.global_limit, self.secret, self.scope = per_ip, global_limit, secret.encode(), scope
        self._transactional = _fs.transactional

    def _key(self, ip: str, day: str) -> str:
        return hmac.new(self.secret, f"{self.scope}|{day}|{ip}".encode(), hashlib.sha256).hexdigest()[:32]

    def consume(self, ip: str) -> None:
        if not self.per_ip and not self.global_limit:
            return
        day, resets_at = _today()
        col = self.db.collection(self.COLLECTION)
        grefs = col.document(f"{self.scope}-{day}-global")
        irefs = col.document(f"{self.scope}-{day}-{self._key(ip, day)}")
        expires = resets_at + timedelta(days=1)         # keep a day past the reset, then the TTL policy removes it
        per_ip, global_limit = self.per_ip, self.global_limit

        @self._transactional
        def run(txn):
            g = grefs.get(transaction=txn).to_dict() or {}
            i = irefs.get(transaction=txn).to_dict() or {}
            if global_limit and g.get("count", 0) >= global_limit:
                raise RateLimited("global", resets_at)
            if per_ip and i.get("count", 0) >= per_ip:
                raise RateLimited("ip", resets_at)
            txn.set(grefs, {"count": g.get("count", 0) + 1, "expires_at": expires})
            txn.set(irefs, {"count": i.get("count", 0) + 1, "expires_at": expires})

        run(self.db.transaction())

    def refund(self, ip: str) -> None:
        """Give back one unit (used when the request turned out not to be a real conversion, e.g. a scanned PDF)."""
        if not self.per_ip and not self.global_limit:
            return
        day, resets_at = _today()
        col = self.db.collection(self.COLLECTION)
        refs = [col.document(f"{self.scope}-{day}-global"), col.document(f"{self.scope}-{day}-{self._key(ip, day)}")]
        expires = resets_at + timedelta(days=1)

        @self._transactional
        def run(txn):
            snaps = [r.get(transaction=txn).to_dict() or {} for r in refs]
            for ref, data in zip(refs, snaps):
                if data.get("count", 0) > 0:
                    txn.set(ref, {"count": data["count"] - 1, "expires_at": expires})

        run(self.db.transaction())


def _this_month():
    now = datetime.now(TAIPEI)
    nxt = (now.replace(day=1) + timedelta(days=32)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return now.strftime("%Y%m"), nxt


class InMemoryMonthlyBudget:
    """Pages a month for one costly service (scanned-page recognition), site-wide. take(n) grants what is left, up to n;
    give_back(n) returns what was granted but not used. One process only (local development and tests)."""

    def __init__(self, monthly: int):
        self.monthly = monthly
        self._used = {}
        self._lock = threading.Lock()

    def take(self, n: int) -> int:
        month, _ = _this_month()
        with self._lock:
            used = self._used.get(month, 0)
            granted = max(0, min(n, self.monthly - used))
            self._used = {month: used + granted}
            return granted

    def give_back(self, n: int) -> None:
        if n <= 0:
            return
        month, _ = _this_month()
        with self._lock:
            self._used[month] = max(0, self._used.get(month, 0) - n)


class FirestoreMonthlyBudget:
    """Same interface, shared by all instances: one document per month (with expires_at for the TTL policy)."""

    COLLECTION = "ratelimits"

    def __init__(self, monthly: int, scope: str, client=None):
        if client is None:
            from google.cloud import firestore
            client = firestore.Client()
        from google.cloud import firestore as _fs
        self.db, self.monthly, self.scope = client, monthly, scope
        self._transactional = _fs.transactional

    def _ref(self):
        month, nxt = _this_month()
        return self.db.collection(self.COLLECTION).document(f"{self.scope}-{month}"), nxt + timedelta(days=35)

    def take(self, n: int) -> int:
        ref, expires = self._ref()
        monthly = self.monthly

        @self._transactional
        def run(txn):
            used = (ref.get(transaction=txn).to_dict() or {}).get("count", 0)
            granted = max(0, min(n, monthly - used))
            if granted:
                txn.set(ref, {"count": used + granted, "expires_at": expires})
            return granted

        return run(self.db.transaction())

    def give_back(self, n: int) -> None:
        if n <= 0:
            return
        ref, expires = self._ref()

        @self._transactional
        def run(txn):
            used = (ref.get(transaction=txn).to_dict() or {}).get("count", 0)
            txn.set(ref, {"count": max(0, used - n), "expires_at": expires})

        run(self.db.transaction())
