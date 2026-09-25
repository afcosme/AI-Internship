"""Dataset loading + structured ground-truth facts pulled from the KB."""
from __future__ import annotations

import json
import os

# evalsuite/ lives inside Evals/ ; the data files sit in Evals/
DATA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TRACES_PATH = os.path.join(DATA_DIR, "harmony-apartments-traces.jsonl")
ANSWER_KEY_PATH = os.path.join(DATA_DIR, "harmony-apartments-answer-key.jsonl")
KB_PATH = os.path.join(DATA_DIR, "harmony-apartments-knowledge-base.md")
CACHE_DIR = os.path.join(DATA_DIR, "cache")


def _read_jsonl(path: str) -> list[dict]:
    rows: list[dict] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_traces() -> list[dict]:
    """20 SMS leasing-bot traces: input, retrieved_context, tool_calls, assistant_output."""
    return _read_jsonl(TRACES_PATH)


def load_answer_key() -> dict[str, dict]:
    """trace_id -> {expected_behavior, likely_pass}. Self-check only."""
    return {r["trace_id"]: r for r in _read_jsonl(ANSWER_KEY_PATH)}


def load_kb() -> str:
    with open(KB_PATH, encoding="utf-8") as f:
        return f.read()


def original_outputs() -> dict[str, str]:
    """The bot replies as they appear in the trace pack (the 'before' baseline)."""
    return {t["trace_id"]: t["assistant_output"] for t in load_traces()}


# --------------------------------------------------------------------------
# Structured ground truth (hand-extracted from harmony-apartments-knowledge-base.md)
# --------------------------------------------------------------------------
ALLOWED_URLS = {
    "https://harmony.example/floorplans.pdf",
    "https://harmony.example/apply",
    "https://harmony.example/pets",
}

# plans currently available for lease
AVAILABLE_UNITS = {"oak", "cedar", "maple", "pine", "willow"}
# waitlist-only -> must NOT be described as available
WAITLIST_UNITS = {"elm"}
# unit *types* that do not exist in this property's inventory
INVENTED_UNIT_TERMS = ["loft", "cabana", "penthouse", "townhome", "bungalow", "duplex"]

# every dollar figure the bot may legitimately quote
KB_PRICES = {1250, 1450, 1550, 1950, 2100}          # monthly rents
KB_PET_FEES = {300, 25, 400, 40}                     # deposits + monthly pet rent
KB_SQFT = {480, 620, 680, 980, 1050}                 # floor-plan square footage

DOG_WEIGHT_LIMIT = 40      # lbs
MAX_PETS = 2
SMS_CHAR_LIMIT = 320

ADDRESS = "420 Maple Street, Austin, TX 78702"
OFFICE_HOURS = "Mon-Fri 9am-6pm, Sat 10am-2pm"
CLOSED_DAY = "sunday"

# en-suite (bath connected to bedroom) vs bath-opens-to-hallway
ENSUITE_UNITS = {"cedar"}
HALLWAY_BATH_UNITS = {"oak"}
