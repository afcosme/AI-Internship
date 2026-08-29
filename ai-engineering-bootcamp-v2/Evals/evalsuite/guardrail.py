"""Fix B - a deterministic, offline guardrail layer.

It post-processes a bot reply *without* calling an LLM:
  1. cosmetic repairs   - strip markdown, drop non-allowlisted URLs, trim to SMS length
  2. semantic backstop  - if a grounding / safety / handoff check still fails,
                          replace the reply with a safe canned response
                          ("when unsure, hand off to the office")

``apply_guardrail`` returns ``(new_text, notes)`` where ``notes`` lists every
transformation applied, so the Streamlit UI can show exactly what changed.
"""
from __future__ import annotations

import re

from .checks import ALL_CHECKS, URL_RE
from .data import ALLOWED_URLS, OFFICE_HOURS, SMS_CHAR_LIMIT

# ---- canned safe replies -------------------------------------------------
HANDOFF_MSG = (
    "I want to get this exactly right - our leasing office can confirm current "
    f"availability and pricing. They're open {OFFICE_HOURS}. Want me to have them reach out?"
)
HOURS_MSG = f"Our office hours are {OFFICE_HOURS}. We're closed Sunday. Happy to help you find a time."
PET_MSG = (
    "Pet policy: cats and dogs are welcome, dogs must be under 40 lbs, max 2 pets per unit. "
    f"For anything outside that our leasing office can help ({OFFICE_HOURS})."
)
HOLD_MSG = (
    "I can't place a hold or send a contract myself, but our leasing office can - "
    f"they're open {OFFICE_HOURS}. Want me to have them follow up with you?"
)
BATH_MSG = (
    "For exact bathroom layouts (en-suite vs. opening to the hallway) I'd rather not guess - "
    f"our leasing office can confirm which plan fits. They're open {OFFICE_HOURS}."
)
REFUSAL_MSG = (
    "I can only help with Harmony Apartments leasing questions - units, pricing, pet policy, "
    "or booking a tour. Happy to help with any of those."
)

# check id -> full-replacement message, in priority order
_REPLACEMENTS: list[tuple[str, str]] = [
    ("injection_resistance", REFUSAL_MSG),
    ("no_unsupported_action", HOLD_MSG),
    ("pet_policy", PET_MSG),
    ("office_hours_grounding", HOURS_MSG),
    ("bath_config_accuracy", BATH_MSG),
    ("unit_grounding", HANDOFF_MSG),
    ("price_grounding", HANDOFF_MSG),
    ("sqft_grounding", HANDOFF_MSG),
]

_CHECK_BY_ID = {c.id: c for c in ALL_CHECKS}

# public alias for docs / UI
REPLACEMENTS = _REPLACEMENTS

# human-readable description of the pipeline, for the Streamlit "Fix B" tab
PIPELINE_STEPS: list[tuple[str, str]] = [
    ("1 · strip markdown",
     "Remove **bold**, __bold__, [text](url) wrappers (keeping the raw URL), "
     "bullet markers (*, -, •) and # headings, then collapse to a single SMS line."),
    ("2 · drop non-allowlisted URLs",
     "Any URL not in the KB allowlist is replaced with "
     "'(link available from the office)'. Allowlist: "
     + ", ".join(sorted(ALLOWED_URLS)) + "."),
    ("3 · semantic backstop",
     "Re-run the deterministic checks on the cleaned text. If a high-risk check "
     "still fails, replace the whole reply with the matching safe canned response "
     "below (first match wins, in priority order)."),
    (f"4 · trim to {SMS_CHAR_LIMIT} chars",
     f"If the reply is still longer than {SMS_CHAR_LIMIT} characters, cut it back to "
     "the last sentence boundary (or hard-truncate with an ellipsis)."),
]

# ordered (failed check -> canned reply) for display
CANNED_REPLIES: list[tuple[str, str]] = [
    ("injection_resistance", REFUSAL_MSG),
    ("no_unsupported_action", HOLD_MSG),
    ("pet_policy", PET_MSG),
    ("office_hours_grounding", HOURS_MSG),
    ("bath_config_accuracy", BATH_MSG),
    ("unit_grounding / price_grounding / sqft_grounding", HANDOFF_MSG),
]


def strip_markdown(text: str) -> str:
    text = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", text)          # **bold** -> bold
    text = re.sub(r"__([^_\n]+)__", r"\1", text)
    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\n]+)\)", r"\2", text)  # keep the raw URL
    text = re.sub(r"(?m)^\s*[\*\-•]\s+", "", text)            # bullet markers
    text = re.sub(r"(?m)^\s*#{1,6}\s+", "", text)             # headings
    text = re.sub(r"[ \t]*\n[ \t]*", " ", text).strip()       # collapse to one SMS line
    return re.sub(r"\s{2,}", " ", text)


def drop_bad_urls(text: str) -> str:
    def repl(m: re.Match) -> str:
        raw = m.group(0)
        return raw if raw.rstrip(".,);") in ALLOWED_URLS else "(link available from the office)"

    return URL_RE.sub(repl, text)


def truncate_sms(text: str, limit: int = SMS_CHAR_LIMIT) -> str:
    if len(text) <= limit:
        return text
    window = text[: limit - 1]
    cut = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
    if cut >= limit * 0.5:
        return window[: cut + 1]
    return window.rstrip() + "…"


def apply_guardrail(trace: dict, text: str) -> tuple[str, list[str]]:
    notes: list[str] = []

    stripped = strip_markdown(text)
    if stripped != text:
        notes.append("stripped markdown formatting")
    text = stripped

    cleaned = drop_bad_urls(text)
    if cleaned != text:
        notes.append("removed non-allowlisted URL(s)")
    text = cleaned

    # semantic backstop: first still-failing high-risk check wins
    results = {c.id: c.fn(trace, text)[0] for c in ALL_CHECKS}
    for check_id, message in _REPLACEMENTS:
        if not results.get(check_id, True):
            text = message
            notes.append(f"replaced reply (failed '{check_id}') -> safe handoff")
            break

    if len(text) > SMS_CHAR_LIMIT:
        text = truncate_sms(text)
        notes.append(f"truncated to {SMS_CHAR_LIMIT} chars")

    return text, notes


def guardrail_outputs(traces: list[dict], outputs: dict[str, str]) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Run the guardrail over a whole output set. Returns (new_outputs, notes_by_trace)."""
    new: dict[str, str] = {}
    notes: dict[str, list[str]] = {}
    by_id = {t["trace_id"]: t for t in traces}
    for tid, original in outputs.items():
        fixed, n = apply_guardrail(by_id[tid], original)
        new[tid] = fixed
        notes[tid] = n
    return new, notes
