"""
The memory-aware agent loop — this is where memory meets the capstone.

Per turn:

  1. LOAD    relevant_memory_block(store, user_id, message)  -> injected into
             the agent's instruction before the model runs.
  2. TURN    the ADK agent answers (same local support tools as the capstone).
  3. PROPOSE propose_memory_writes(...) returns AT MOST 3 candidates.
  4. GATE    write_gate.filter_candidates(...) drops anything that isn't a
             stable preference / durable project fact. Raw tool output can
             never reach the store.
  5. APPLY   survivors are written with memory_replace(source="agent").

Each MemoryAgentSession builds a FRESH ADK runner + session, so nothing is
carried over in memory between sessions — cross-session recall comes only
from the JSON store on disk.

The critical, non-negotiable rules also live in CLAUDE.md / AGENTS.md so a
coding agent keeps them above the compaction line.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from pathlib import Path

from memory_store import JsonMemoryStore
from write_gate import MemoryCandidate, filter_candidates

# ADK logs a full traceback at ERROR level before re-raising, even when the
# caller handles the exception. We surface failures ourselves via turn_error,
# so keep these quiet.
for _name in ("google_adk", "google.adk", "google_genai", "google.genai"):
    logging.getLogger(_name).setLevel(logging.CRITICAL)

MODEL = "gemini-3.6-flash"

_KEY_PLACEHOLDERS = {"", "your_google_api_key_here", "your_api_key_here", "changeme", "todo"}


def has_real_api_key() -> bool:
    """True only if GOOGLE_API_KEY is set to something that isn't an obvious placeholder."""
    return os.getenv("GOOGLE_API_KEY", "").strip().lower() not in _KEY_PLACEHOLDERS

BASE_INSTRUCTION = (
    "You are the customer-support assistant for the ADK capstone. "
    "Help with billing, technical, and shipping questions. Be concise and friendly. "
    "Use your tools when they apply; otherwise answer directly."
)

# ----------------------------------------------------------------------
# Step 1 — LOAD relevant memory
# ----------------------------------------------------------------------

def relevant_memory_block(store: JsonMemoryStore, user_id: str, message: str, *, limit: int = 8) -> str:
    """Return a short plain-text block of the memories worth showing this turn."""
    mems = store.memory_list(user_id)
    if not mems:
        return ""

    words = set(re.findall(r"[a-z0-9]+", message.lower()))
    scored: list[tuple[float, str, dict]] = []
    for key, rec in mems.items():
        hay = set(re.findall(r"[a-z0-9]+", f"{key} {rec['value']}".lower()))
        overlap = len(words & hay)
        # preferences about tone/format are always relevant; give them a floor
        floor = 1.0 if rec.get("kind") == "preference" else 0.0
        scored.append((overlap + floor, key, rec))

    scored.sort(key=lambda t: t[0], reverse=True)
    lines = [f"- {key}: {rec['value']}" for score, key, rec in scored[:limit] if score > 0]
    if not lines:
        return ""
    return "Known facts about this user (from durable memory):\n" + "\n".join(lines)


def build_instruction(store: JsonMemoryStore, user_id: str, message: str) -> str:
    block = relevant_memory_block(store, user_id, message)
    return f"{BASE_INSTRUCTION}\n\n{block}".strip() if block else BASE_INSTRUCTION


# ----------------------------------------------------------------------
# Step 3 — PROPOSE writes (<= 3). LLM if a key is set, else heuristic.
# ----------------------------------------------------------------------

# (pattern, key, kind). Capture group 1 is the value. Name/location patterns
# only match capitalized tokens so they stop cleanly at "and", "but", etc.
_NAME = r"([A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+){0,2})"
_HEURISTICS: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(rf"\bmy name is {_NAME}"), "preferred_name", "preference"),
    (re.compile(rf"\bcall me {_NAME}"), "preferred_name", "preference"),
    (re.compile(rf"\bI(?:'m| am)? ?(?:based|located) in {_NAME}"), "location", "preference"),
    (re.compile(r"\bmy timezone is ([\w/+\-:]{2,20})", re.I), "timezone", "preference"),
    (re.compile(r"\bI prefer ([^.?!\n]{3,110})", re.I), "general_preference", "preference"),
    (re.compile(r"\b(?:please )?always (?:respond|reply|answer)(?:\s+in|\s+with)? ([^.?!\n]{3,80})", re.I), "response_style", "preference"),
    (re.compile(r"\bkeep (?:it|answers|responses)? ?(short|brief|concise|detailed|terse)\b", re.I), "verbosity", "preference"),
    (re.compile(r"\bwe use ([A-Za-z0-9 ,./+\-]{2,80})", re.I), "project_stack", "project_fact"),
    (re.compile(r"\bour (?:project|product|app) is ([^.?!\n]{3,80})", re.I), "project_description", "project_fact"),
    (re.compile(r"\bmy account email is ([\w.\-]+@[\w.\-]+)", re.I), "account_email", "project_fact"),
]


def _heuristic_candidates(user_message: str) -> list[MemoryCandidate]:
    out: list[MemoryCandidate] = []
    for pat, key, kind in _HEURISTICS:
        m = pat.search(user_message)
        if m:
            value = m.group(1).strip().rstrip(".")
            out.append(MemoryCandidate(key=key, value=value, kind=kind, confidence=0.8))
    # de-dupe by key, keep first
    seen: set[str] = set()
    deduped = []
    for c in out:
        if c.key not in seen:
            seen.add(c.key)
            deduped.append(c)
    return deduped[:3]


_LLM_PROMPT = """You extract DURABLE memory from one support exchange.

Return a JSON list of AT MOST 3 objects: {{"key": snake_case, "value": short string, "kind": "preference"|"project_fact", "confidence": 0..1}}.

KEEP only: stable user preferences (tone, format, name, timezone) and durable
project facts (stack, account identifiers, product description).
DROP: anything true only right now, questions, and ANY raw tool / function
output. If nothing durable, return [].

USER: {user}
ASSISTANT: {assistant}

JSON:"""


def _llm_candidates(user_message: str, assistant_message: str) -> list[MemoryCandidate]:
    try:
        from google import genai  # provided by google-genai (a capstone dep)
    except Exception:
        return []
    try:
        client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])
        resp = client.models.generate_content(
            model=MODEL,
            contents=_LLM_PROMPT.format(user=user_message, assistant=assistant_message),
        )
        text = (resp.text or "").strip()
        text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
        raw = json.loads(text)
        return [MemoryCandidate.coerce(x) for x in raw][:3]
    except Exception as exc:  # never let memory extraction break the turn
        print(f"[memory] LLM extraction skipped: {exc}", file=sys.stderr)
        return []


def propose_memory_writes(user_message: str, assistant_message: str, *, allow_llm: bool = True) -> list[MemoryCandidate]:
    """At most 3 candidates. LLM when GOOGLE_API_KEY is set, heuristic otherwise."""
    if allow_llm and has_real_api_key():
        cands = _llm_candidates(user_message, assistant_message)
        if cands:
            return cands[:3]
    return _heuristic_candidates(user_message)


# ----------------------------------------------------------------------
# Steps 4 & 5 — GATE then APPLY
# ----------------------------------------------------------------------

def apply_memory_writes(store: JsonMemoryStore, user_id: str, candidates: list[MemoryCandidate]):
    accepted, rejected = filter_candidates(candidates, limit=3)
    for c in accepted:
        store.memory_replace(user_id, c.key, c.value, kind=c.kind,
                             confidence=c.confidence, source="agent")
    return accepted, rejected


# ----------------------------------------------------------------------
# The session wrapper
# ----------------------------------------------------------------------

def _load_support_tools():
    """Reuse the capstone's local support tools if importable; else local copies."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from demo1_routing import lookup_invoice, search_knowledge_base, check_system_status  # noqa
        return [lookup_invoice, search_knowledge_base, check_system_status]
    except Exception:
        def lookup_invoice(customer_email: str) -> dict:
            """Look up the most recent invoice for a customer by email."""
            table = {
                "jane@example.com": {"invoice_id": "INV-2024-001", "amount": "$99.00", "status": "paid", "plan": "Pro Monthly"},
                "bob@example.com": {"invoice_id": "INV-2024-002", "amount": "$299.00", "status": "overdue", "plan": "Enterprise Annual"},
            }
            return table.get(customer_email.lower(), {"error": f"no invoice for {customer_email}"})

        def search_knowledge_base(query: str) -> dict:
            """Search the knowledge base for a technical solution."""
            kb = {
                "login": "Clear cache, try incognito, reset password.",
                "crash": "Update to v3.2.1, clear app data, check OS version.",
                "slow": "Check internet (min 5 Mbps), close other apps.",
            }
            for k, v in kb.items():
                if k in query.lower():
                    return {"topic": k, "solution": v}
            return {"topic": "general", "solution": "No specific article found."}

        def check_system_status() -> dict:
            """Return current platform service status."""
            return {"overall": "operational", "auth_service": "degraded"}

        return [lookup_invoice, search_knowledge_base, check_system_status]


class MemoryAgentSession:
    """One conversation. Fresh ADK runner/session; durable memory via the JSON store."""

    def __init__(self, user_id: str, store: JsonMemoryStore | None = None, app_name: str = "memory-capstone"):
        self.user_id = user_id
        self.store = store or JsonMemoryStore()
        self.app_name = app_name
        self._tools = _load_support_tools()
        self._adk_ready = False
        try:
            from google.adk.sessions import InMemorySessionService  # noqa
            self._InMemorySessionService = InMemorySessionService
            self._adk_ready = has_real_api_key()
        except Exception:
            self._InMemorySessionService = None

    # -- the loop --------------------------------------------------------

    @staticmethod
    def _stub_response(message: str, reason: str = "no usable GOOGLE_API_KEY") -> str:
        return f"[offline stub — {reason}; the memory loop below still runs] You said: {message}"

    def send(self, message: str) -> dict:
        """Run one full turn: load -> answer -> propose -> gate -> apply.

        A model/API failure (bad key, quota, network) is caught here and
        downgraded to an offline stub, so the memory loop — the point of the
        assignment — always completes.
        """
        instruction = build_instruction(self.store, self.user_id, message)
        memory_used = relevant_memory_block(self.store, self.user_id, message)

        turn_error = None
        if self._adk_ready:
            try:
                response = self._run_adk_turn(instruction, message)
            except Exception as exc:
                turn_error = f"{type(exc).__name__}: {exc}"
                short = str(exc).split("\n", 1)[0][:200]
                print(f"[agent] model turn failed, using offline stub — {short}", file=sys.stderr)
                response = self._stub_response(message, "model turn failed")
        else:
            response = self._stub_response(message)

        # If the live turn failed (often an auth error), don't bother calling the
        # LLM extractor with the same broken key — go straight to heuristics.
        proposed = propose_memory_writes(message, response, allow_llm=turn_error is None)
        accepted, rejected = apply_memory_writes(self.store, self.user_id, proposed)

        return {
            "response": response,
            "turn_error": turn_error,
            "memory_used": memory_used,
            "proposed": [vars(c) for c in proposed],
            "accepted": [vars(c) for c in accepted],
            "rejected": [{"candidate": vars(c), "reason": r} for c, r in rejected],
        }

    def _run_adk_turn(self, instruction: str, message: str) -> str:
        import asyncio

        from google.adk.agents import Agent
        from google.adk.runners import Runner
        from google.genai import types

        agent = Agent(name="support_with_memory", model=MODEL,
                      instruction=instruction, tools=self._tools)

        async def _go() -> str:
            svc = self._InMemorySessionService()
            runner = Runner(agent=agent, app_name=self.app_name, session_service=svc)
            session = await svc.create_session(app_name=self.app_name, user_id=self.user_id)
            content = types.Content(role="user", parts=[types.Part(text=message)])
            final = "(no response)"
            async for event in runner.run_async(user_id=self.user_id, session_id=session.id, new_message=content):
                if event.is_final_response() and event.content and event.content.parts:
                    final = event.content.parts[0].text
            return final

        return asyncio.run(_go())


# ----------------------------------------------------------------------
# Manual two-session demo:  python memory_agent.py
# ----------------------------------------------------------------------

if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    store = JsonMemoryStore()
    uid = "agent_demo_user"

    print("=== SESSION 1 (teaches the agent something durable) ===")
    s1 = MemoryAgentSession(uid, store)
    out = s1.send("Hi, my name is Andres and I prefer short bullet-point answers.")
    if out["turn_error"]:
        print("note: live model turn skipped —", out["turn_error"].split("\n", 1)[0])
    print("assistant:", out["response"])
    print("accepted writes:", json.dumps(out["accepted"], indent=2))
    print("rejected:", json.dumps(out["rejected"], indent=2))

    print("\n(imagine the process restarts here — nothing kept in memory)\n")

    print("=== SESSION 2 (brand-new session, reads from disk) ===")
    s2 = MemoryAgentSession(uid, JsonMemoryStore())  # fresh store handle, fresh session
    out2 = s2.send("Can you remind me what plan bob@example.com is on?")
    print("memory loaded for this turn:\n", out2["memory_used"] or "(none)")
    print("assistant:", out2["response"])

    print("\n--- cross-session recall check ---")
    recalled = JsonMemoryStore().memory_list(uid)
    print(json.dumps({k: v["value"] for k, v in recalled.items()}, indent=2))
    name_recalled = any("andres" in v["value"].lower() for v in recalled.values())
    assert recalled and name_recalled, "expected session 1's facts (incl. the name) to persist across sessions"
    print("PASS — a fresh session read back what session 1 wrote, no restating.")
