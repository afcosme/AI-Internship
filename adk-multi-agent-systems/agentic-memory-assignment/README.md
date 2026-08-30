# Agentic Memory — capstone extension (Path A)

Adds a **durable human-memory store** to the ADK Multi-Agent Systems capstone
(`../`). The support agent now remembers stable facts about a user across
sessions, processes, and redeploys — without the user restating them.

---

## The design, in simple terms

**What we store.** Two kinds of things only:
- *stable user preferences* — name, tone, response format, verbosity, timezone, language
- *durable project facts* — stack/tooling, product description, account identifiers

**When we write.** After every agent turn, an extractor proposes **at most 3**
candidate memories. Each one must pass the **write gate** (`write_gate.py`)
before it touches disk. The gate rejects: raw tool output / JSON dumps,
anything time-bound ("today", "currently", "this session"), questions,
low-confidence guesses (< 0.70), and anything over 240 characters. So
task-local scratch never becomes long-term memory.

**Where it lives.** One JSON file, `data/memory_store.json` (override with
`MEMORY_STORE_PATH`). Namespaced per `user_id`. Writes are atomic
(temp file + rename), so a crash mid-write can't corrupt it. On Render it
sits on a mounted persistent disk, so it survives restarts and deploys.

**How we retrieve.** Before every turn, `relevant_memory_block()` scores the
user's memories by word overlap with the incoming message (preferences get a
relevance floor so tone/format always apply), takes the top few, and injects
them into the agent's instruction as plain text.

**When we forget.** `forget(user_id, key)` deletes one memory; last write
wins on a key conflict. Every write and delete is appended to an `audit` log
in the same file (capped at 500 entries). There is no automatic TTL yet —
the store is small and the write gate already keeps out anything transient,
so time-based expiry isn't needed at this scale.

---

## Files

| File | Role |
|---|---|
| `memory_store.py` | `JsonMemoryStore` — durable `memory_get` / `memory_replace` / `memory_list` |
| `write_gate.py` | `passes_write_gate(candidate) -> (ok, reason)` — the only door to disk |
| `memory_cli.py` | `set` / `get` / `list` / `forget` / `audit` / `prove` |
| `memory_agent.py` | the per-turn loop: **load → answer → propose ≤3 → gate → apply** |
| `memory_api.py` | FastAPI endpoint for the public HTTPS deploy (no LLM, no keys) |
| `streamlit_memory_demo.py` | two-button cross-session recall demo |
| `CLAUDE.md` / `AGENTS.md` | critical memory rules, kept above the compaction line |
| `DEPLOY.md` · `render.yaml` · `requirements-api.txt` | Render deploy: steps, blueprint, slim deps |

---

## Cross-session recall proof (CLI)

```bash
cd adk-multi-agent-systems/agentic-memory-assignment
python memory_cli.py prove
```

```
── session 1: writing in this process ──
saved  prove_demo/coffee_order = 'oat flat white, no sugar'  (preference, conf=0.95)

── session 2: a brand-new process reads it back ──
oat flat white, no sugar

PASS — session 2 recalled 'oat flat white, no sugar' with no shared memory, no restated input.
```

Two separate `python` processes. The second one shares nothing in memory with
the first — it reads the fact back from the JSON file.

Do it by hand:

```bash
python memory_cli.py set  --user u1 --key verbosity --value "concise, bullet points" \
                          --kind preference --confidence 0.95
#    ... process exits ...
python memory_cli.py get  --user u1 --key verbosity      # -> concise, bullet points
python memory_cli.py list --user u1
```

Watch the gate block bad writes:

```bash
python memory_cli.py set --user u1 --key status --value "currently debugging login" \
                         --kind project_fact --confidence 0.9
# BLOCKED by write gate: value is task-local, not stable (contains 'currently')

python memory_cli.py set --user u1 --key dump \
                         --value '{"function_response": {"name": "lookup_invoice"}}' \
                         --kind project_fact --confidence 0.9
# BLOCKED by write gate: value starts like a JSON/HTML blob — raw tool output is not memory
```

---

## Wired into the agent loop

`memory_agent.py` — `MemoryAgentSession.send(message)` runs, in order:

1. **LOAD** `relevant_memory_block(store, user_id, message)` → injected into the
   ADK agent's `instruction`.
2. **TURN** the agent answers, using the same local support tools as the
   capstone (`lookup_invoice`, `search_knowledge_base`, `check_system_status`).
3. **PROPOSE** `propose_memory_writes(...)` → **≤ 3** candidates. Uses Gemini
   when `GOOGLE_API_KEY` is set, a regex extractor otherwise. Raw tool dumps
   are never proposed.
4. **GATE** `filter_candidates(...)` drops anything failing `passes_write_gate`.
5. **APPLY** survivors written with `memory_replace(..., source="agent")`.

Each `MemoryAgentSession` builds a **fresh** ADK `Runner` + `InMemorySessionService`,
so nothing carries between sessions in memory — recall comes only from disk.

```bash
python memory_agent.py      # runs a two-session demo end to end
```

The non-negotiable rules live in `CLAUDE.md` / `AGENTS.md` so a coding agent
keeps them above the context-compaction line, not just in chat.

---

## Streamlit recall demo

```bash
pip install -r requirements.txt
streamlit run streamlit_memory_demo.py
```

- **💾 Save preference** — runs the write gate, then `memory_replace()` to disk (Session A).
- **🆕 New session recall** — deletes every in-memory chat key from
  `st.session_state`, builds a brand-new `MemoryAgentSession`, and shows what
  it recalls for that `user_id` **straight from the JSON file** — the injected
  memory block, a table of records, and raw JSON.

The new session never sees Session A's chat history. Screenshot both panels
for the submission.

---

## Public deploy (Render)

`memory_api.py` deploys as its own web service. Full click-by-click dashboard
instructions are in **[DEPLOY.md](DEPLOY.md)**; the short version:

- **Root Directory:** `adk-multi-agent-systems/agentic-memory-assignment`
- **Build:** `pip install -r requirements-api.txt`  *(slim — just fastapi + uvicorn)*
- **Start:** `uvicorn memory_api:app --host 0.0.0.0 --port $PORT`
- **Health check:** `/healthz`
- **For "survives restart":** Starter instance + a 1 GB disk mounted at `/var/data`,
  plus env var `MEMORY_STORE_PATH=/var/data/memory_store.json`. (Render disks
  need a paid instance; the Free plan's filesystem is wiped on redeploy/spin-down.)

`render.yaml` in this folder records those settings for reference. No API keys
are needed — the service is just the store + the write gate.

Prove it across sessions once it's live:

```bash
APP=https://<your-app>.onrender.com
curl -X POST $APP/memory/stranger -H 'content-type: application/json' \
  -d '{"key":"preferred_name","value":"Sam","kind":"preference","confidence":0.95}'

# Render dashboard -> Manual Deploy -> Restart service, then:
curl $APP/memory/stranger/preferred_name    # -> "Sam"
```

---

## Local setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add GOOGLE_API_KEY only for a real model turn
```

The store, CLI, write gate, and the recall half of the Streamlit demo run
with **no API key**.
