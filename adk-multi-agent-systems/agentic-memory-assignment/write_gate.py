"""
The write gate.

Everything that wants to persist a memory has to pass through here first.
The rule from the assignment: only keep **stable user preferences** and
**durable project facts**. No task-local scratch, no raw tool output.

``passes_write_gate(candidate)`` returns ``(ok: bool, reason: str)``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

ALLOWED_KINDS = {"preference", "project_fact"}
MAX_VALUE_LEN = 240
MIN_CONFIDENCE = 0.70
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,48}$")

# Words that mean "true only right now" -> not durable.
VOLATILE_MARKERS = [
    "today", "right now", "currently", "at the moment", "this session",
    "just now", "for now", "temporarily", "tomorrow", "yesterday",
    "this turn", "asap", "in a minute", "later today",
]

# Fingerprints of a raw tool / function dump -> never store these.
TOOL_DUMP_MARKERS = [
    "function_call", "function_response", '"role":', "'role':",
    "traceback (most recent call last)", "stdout", "stderr",
    "```json", "```py", "<html", "http/1.1", "status_code",
]


@dataclass
class MemoryCandidate:
    key: str
    value: str
    kind: str = "preference"
    confidence: float = 1.0

    @classmethod
    def coerce(cls, obj: Any) -> "MemoryCandidate":
        if isinstance(obj, cls):
            return obj
        d = dict(obj)
        return cls(
            key=str(d.get("key", "")).strip(),
            value=str(d.get("value", "")).strip(),
            kind=str(d.get("kind", "preference")).strip().lower(),
            confidence=float(d.get("confidence", 1.0)),
        )


def passes_write_gate(candidate: Any) -> tuple[bool, str]:
    c = MemoryCandidate.coerce(candidate)
    value_l = c.value.lower()

    if c.kind not in ALLOWED_KINDS:
        return False, f"kind {c.kind!r} is not durable (allowed: {sorted(ALLOWED_KINDS)})"

    if not KEY_RE.match(c.key):
        return False, f"key {c.key!r} is not a clean snake_case slug"

    if not c.value:
        return False, "empty value"

    if len(c.value) > MAX_VALUE_LEN:
        return False, f"value is {len(c.value)} chars (max {MAX_VALUE_LEN}) — looks like a dump, not a fact"

    if c.value[:1] in "{[<":
        return False, "value starts like a JSON/HTML blob — raw tool output is not memory"

    for marker in TOOL_DUMP_MARKERS:
        if marker in value_l:
            return False, f"value contains tool-dump marker {marker!r}"

    for marker in VOLATILE_MARKERS:
        if marker in value_l:
            return False, f"value is task-local, not stable (contains {marker!r})"

    if c.value.rstrip().endswith("?"):
        return False, "value is a question, not a settled fact"

    if c.confidence < MIN_CONFIDENCE:
        return False, f"confidence {c.confidence:.2f} below threshold {MIN_CONFIDENCE:.2f}"

    return True, "ok"


def filter_candidates(candidates: list[Any], limit: int = 3) -> tuple[list[MemoryCandidate], list[tuple[MemoryCandidate, str]]]:
    """Split a proposal list into (accepted, rejected-with-reason). Caps accepted at ``limit``."""
    accepted: list[MemoryCandidate] = []
    rejected: list[tuple[MemoryCandidate, str]] = []
    for raw in candidates[: max(limit * 3, limit)]:
        c = MemoryCandidate.coerce(raw)
        ok, reason = passes_write_gate(c)
        if ok and len(accepted) < limit:
            accepted.append(c)
        else:
            rejected.append((c, reason if not ok else "over the 3-write-per-turn limit"))
    return accepted, rejected
