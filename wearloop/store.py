"""A tiny JSON store with atomic writes.

Small enough to read in one sitting, and good enough for one shopper's wardrobe
or a demo instance. The interface hides the file so it can be swapped for a real
database later without touching the service layer.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from typing import Any


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {"photos": {}, "items": {}, "looks": {}, "checks": {}}
        self._load()

    # -- persistence ---------------------------------------------------
    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        with open(self.path, "r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        for key in self._data:
            self._data[key] = loaded.get(key, {})

    def _flush(self) -> None:
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    # -- generic -------------------------------------------------------
    def put(self, collection: str, record: dict) -> dict:
        with self._lock:
            record = dict(record)
            record.setdefault("created_at", now_iso())
            self._data[collection][record["id"]] = record
            self._flush()
            return record

    def get(self, collection: str, record_id: str) -> dict | None:
        with self._lock:
            record = self._data[collection].get(record_id)
            return dict(record) if record else None

    def update(self, collection: str, record_id: str, **changes: Any) -> dict | None:
        with self._lock:
            record = self._data[collection].get(record_id)
            if not record:
                return None
            record.update(changes)
            record["updated_at"] = now_iso()
            self._flush()
            return dict(record)

    def list(self, collection: str) -> list[dict]:
        with self._lock:
            rows = [dict(v) for v in self._data[collection].values()]
        rows.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return rows

    def delete(self, collection: str, record_id: str) -> bool:
        with self._lock:
            if record_id in self._data[collection]:
                del self._data[collection][record_id]
                self._flush()
                return True
            return False

    def clear(self) -> None:
        with self._lock:
            self._data = {"photos": {}, "items": {}, "looks": {}, "checks": {}}
            self._flush()
