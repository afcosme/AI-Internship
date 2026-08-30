"""
Durable human-memory store for the ADK capstone.

One JSON file on disk. It survives process restarts, redeploys, and new
sessions. Three operations only:

    memory_get(user_id, key)      -> the stored value (or None)
    memory_replace(user_id, ...)  -> upsert one memory (last write wins)
    memory_list(user_id)          -> every memory we hold for that user

The file is the source of truth. Nothing here depends on chat history,
an LLM, or a running agent, so a brand-new process can read what an old
process wrote.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Where the file lives. Override with MEMORY_STORE_PATH in the environment
# (the Render deployment sets this to a path on the persistent disk).
DEFAULT_PATH = Path(__file__).parent / "data" / "memory_store.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JsonMemoryStore:
    """Tiny durable key/value memory, namespaced per ``user_id``."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path or os.getenv("MEMORY_STORE_PATH") or DEFAULT_PATH)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write({"version": 1, "users": {}, "audit": []})

    # --- disk I/O -------------------------------------------------------

    def _read(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, FileNotFoundError):
            return {"version": 1, "users": {}, "audit": []}

    def _write(self, data: dict[str, Any]) -> None:
        # Atomic write: dump to a temp file in the same dir, then rename.
        # A crash mid-write can never leave a half-written store.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, sort_keys=True)
                fh.write("\n")
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    # --- public API: get / replace / list ----------------------------

    def memory_get(self, user_id: str, key: str, *, full: bool = False) -> Any:
        """Return the value for ``key`` (or the full record if ``full``). None if absent."""
        record = self._read().get("users", {}).get(user_id, {}).get(key)
        if record is None:
            return None
        return record if full else record["value"]

    def memory_list(self, user_id: str) -> dict[str, dict[str, Any]]:
        """Return ``{key: record}`` for every memory held for ``user_id``."""
        return dict(self._read().get("users", {}).get(user_id, {}))

    def memory_replace(
        self,
        user_id: str,
        key: str,
        value: str,
        *,
        kind: str = "preference",
        confidence: float = 1.0,
        source: str = "user",
    ) -> dict[str, Any]:
        """Upsert one memory. Last write wins. Returns the stored record."""
        data = self._read()
        users = data.setdefault("users", {})
        record = {
            "value": value,
            "kind": kind,
            "confidence": round(float(confidence), 3),
            "source": source,
            "updated_at": _now(),
        }
        users.setdefault(user_id, {})[key] = record
        data.setdefault("audit", []).append(
            {"op": "replace", "user_id": user_id, "key": key,
             "value": value, "source": source, "ts": record["updated_at"]}
        )
        # keep the audit log from growing without bound
        data["audit"] = data["audit"][-500:]
        self._write(data)
        return record

    # --- convenience (not part of the required 3, used by demos) -----

    def forget(self, user_id: str, key: str) -> bool:
        data = self._read()
        user = data.get("users", {}).get(user_id, {})
        if key not in user:
            return False
        del user[key]
        data.setdefault("audit", []).append(
            {"op": "forget", "user_id": user_id, "key": key, "ts": _now()}
        )
        self._write(data)
        return True

    def audit_tail(self, n: int = 20) -> list[dict[str, Any]]:
        return self._read().get("audit", [])[-n:]
