"""結果檔案的存放。第 1 階段：本機資料夾（第 3 階段換成 Cloud Storage，介面不變）。
只存「轉換結果」，不存使用者上傳的原檔。檔名是不可猜的隨機字串。"""
import os
import re
import secrets
import time
from pathlib import Path
from typing import Optional

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")


class LocalStorage:
    def __init__(self, directory: str, ttl_hours: int):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.ttl_sec = ttl_hours * 3600

    KINDS = {"pdf": "pdf", "thumb": "jpg"}      # 結果 PDF 與縮圖，規則相同：私有、24 小時後失效並刪除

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
        """過期或不存在回傳 None（過期的順手刪掉）。"""
        if not _ID_RE.match(rid):
            return None
        p = self.dir / f"{rid}.{self.KINDS[kind]}"
        if not p.exists():
            return None
        if time.time() - p.stat().st_mtime > self.ttl_sec:
            p.unlink(missing_ok=True)
            return None
        return p

    def expires_at(self, rid: str) -> float:
        return (self.dir / f"{rid}.pdf").stat().st_mtime + self.ttl_sec

    def purge(self) -> int:
        n = 0
        for p in list(self.dir.glob("*.pdf")) + list(self.dir.glob("*.jpg")):
            if time.time() - p.stat().st_mtime > self.ttl_sec:
                p.unlink(missing_ok=True)
                n += 1
        return n
