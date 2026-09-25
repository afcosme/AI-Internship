# Critical rules — durable memory (AGENTS.md — mirror of CLAUDE.md)

These rules govern how any agent in this capstone reads and writes the
durable human-memory store. They are here (not only in chat) so they
survive context compaction.

## The store
- One JSON file, `data/memory_store.json` (or `MEMORY_STORE_PATH`).
- Namespaced per `user_id`. Operations: `memory_get`, `memory_replace`, `memory_list`.
- It is the ONLY thing that carries information across sessions. A new
  session starts with empty chat history by design.

## Every turn
1. **Before** the model runs: call `relevant_memory_block(store, user_id, message)`
   and inject it into the agent instruction. Never skip this.
2. **After** the model replies: call `propose_memory_writes(...)`, which returns
   **at most 3** candidates.
3. Pass every candidate through `passes_write_gate(...)`. Persist only those
   that pass, via `memory_replace(..., source="agent")`.

## Write gate — persist ONLY
- **Stable user preferences**: name, tone, response format, verbosity, timezone, language.
- **Durable project facts**: stack/tooling, product description, account identifiers.

## Never persist
- Raw tool output, function-call/response JSON, tracebacks, HTML, logs.
- Anything task-local or time-bound ("today", "right now", "currently", "this session").
- Questions, guesses, or anything with confidence < 0.70.
- Values longer than 240 characters (that's a dump, not a fact).
- More than 3 writes from a single turn.

## Forgetting
- `forget(user_id, key)` deletes one memory. Last write wins on conflict.
- Every write and delete is appended to the `audit` log in the same file.
