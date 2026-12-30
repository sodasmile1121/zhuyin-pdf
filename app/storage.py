"""Storage for result files: a local folder (development) or a private Cloud Storage bucket (production). Same interface.
Only conversion results are stored, never the user's uploaded original. File names are unguessable random strings."""
import os
import re
import secrets
import time
from pathlib import Path
from typing import Optional

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")


class LocalStorage:
    def __init__(self, directory: str, ttl_minutes: int):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.ttl_sec = ttl_minutes * 60

    KINDS = {"pdf": "pdf", "thumb": "jpg"}      # Result PDF and thumbnail follow the same rules: private, expire and are deleted after 24 hours

    def save(self, data: bytes, thumb: Optional[bytes] = None) -> str:
        rid = secrets.token_urlsafe(24)
        for kind, payload in (("pdf", data), ("thumb", thumb)):
            if payload is None:
                continue
            tmp = self.dir / f".{rid}.{kind}.tmp"
            tmp.write_bytes(payload)
            os.replace(tmp, self.dir / f"{rid}.{self.KINDS[kind]}")
        return rid

    def path(self, rid: str, kind: str = "pdf") -> Optional[Path]:
        """Returns None if expired or missing (expired files are deleted on the way)."""
        if not _ID_RE.match(rid):
            return None
        p = self.dir / f"{rid}.{self.KINDS[kind]}"
        if not p.exists():
            return None
        if time.time() - p.stat().st_mtime > self.ttl_sec:
            p.unlink(missing_ok=True)
            return None
        return p

    def read(self, rid: str, kind: str = "pdf") -> Optional[bytes]:
        p = self.path(rid, kind)
        return p.read_bytes() if p else None

    def expires_at(self, rid: str) -> float:
        return (self.dir / f"{rid}.pdf").stat().st_mtime + self.ttl_sec

    def purge(self) -> int:
        n = 0
        for p in list(self.dir.glob("*.pdf")) + list(self.dir.glob("*.jpg")):
            if time.time() - p.stat().st_mtime > self.ttl_sec:
                p.unlink(missing_ok=True)
                n += 1
        return n


class GcsStorage:
    """Results in a private Cloud Storage bucket.

    - The bucket must have public access prevention on and a 1-day lifecycle delete rule as a backstop.
    - Lifecycle rules work in whole days and run lazily, so the app enforces the 24-hour limit itself: reads refuse
      objects older than the TTL, and purge() (called hourly via POST /internal/purge) deletes them.
    - Files are served through the app, so no signed URLs and no service-account keys are needed.
    """

    KINDS = LocalStorage.KINDS

    def __init__(self, bucket: str, ttl_minutes: int, client=None):
        if client is None:
            from google.cloud import storage          # imported lazily: not needed for local development
            client = storage.Client()
        self.client = client
        self.bucket = client.bucket(bucket)
        self.ttl_sec = ttl_minutes * 60

    def save(self, data: bytes, thumb: Optional[bytes] = None) -> str:
        rid = secrets.token_urlsafe(24)
        for kind, payload, ctype in (("pdf", data, "application/pdf"), ("thumb", thumb, "image/jpeg")):
            if payload is not None:
                self.bucket.blob(f"{rid}.{self.KINDS[kind]}").upload_from_string(payload, content_type=ctype)
        return rid

    def _blob(self, rid: str, kind: str):
        if not _ID_RE.match(rid):
            return None
        blob = self.bucket.get_blob(f"{rid}.{self.KINDS[kind]}")
        if blob is None:
            return None
        if time.time() - blob.time_created.timestamp() > self.ttl_sec:
            _delete(blob)
            return None
        return blob

    def read(self, rid: str, kind: str = "pdf") -> Optional[bytes]:
        blob = self._blob(rid, kind)
        return blob.download_as_bytes() if blob else None

    def expires_at(self, rid: str) -> float:
        blob = self.bucket.get_blob(f"{rid}.pdf")
        return (blob.time_created.timestamp() if blob else time.time()) + self.ttl_sec

    def purge(self) -> int:
        n = 0
        for blob in self.client.list_blobs(self.bucket):
            if time.time() - blob.time_created.timestamp() > self.ttl_sec:
                n += _delete(blob)
        return n


def _delete(blob) -> int:
    """Delete a stored result; one already gone counts as done. (Two purges ran at once, the app's own and Cloud
    Scheduler's, both every ten minutes: the second got 404 for a file the first had deleted, the whole purge failed
    with a server error and the rest stayed, 2026-12-30.)"""
    from google.api_core.exceptions import NotFound
    try:
        blob.delete()
        return 1
    except NotFound:
        return 0
