# Evals folder — what each file is and how they fit together

This folder is a self-contained **TRACE** eval suite (Trace → Read → Analyze → Codify → Enforce)
for the Harmony Apartments SMS leasing-bot sample pack.

```
                 ┌─────────────────────────  provided sample pack  ──────────────────────────┐
                 │ harmony-apartments-traces.jsonl      (20 traces: input/context/tools/output)
                 │ harmony-apartments-traces.csv        (same, + blank note columns)
                 │ harmony-apartments-knowledge-base.md (ground truth)
                 │ harmony-apartments-answer-key.jsonl  (self-check: expected_behavior + likely_pass)
                 └───────────────────────────────────────────────────────────────────────────┘
                                              │  loaded by
                                              ▼
                                     evalsuite/data.py ──────────────┐  (also hard-codes KB
                                              │                      │   facts: prices, URLs,
                    ┌─────────────────────────┼──────────────────┐   │   pet limits, sq ft …)
                    ▼                         ▼                  ▼   │
          evalsuite/checks.py       evalsuite/guardrail.py  evalsuite/bot.py
          11 binary assertions       Fix B: offline repair   Fix A: OpenAI bot
          in 6 taxonomy groups       (uses checks.py)        BASELINE vs HARDENED prompt
                    │                         │                  │   │
                    │                         │                  │   └─► cache/llm_<variant>_<model>.json
                    └──────────┬──────────────┴──────────────────┘
                               ▼
                      evalsuite/runner.py
             score_outputs(dict[trace_id -> reply]) -> per-trace rows
             aggregate(rows) -> pass rate, failures by category, TPR/TNR vs answer key
             compare(before, after) -> the before/after deltas
                               │
                 ┌─────────────┴─────────────┐
                 ▼                           ▼
             app.py                       cli.py
        Streamlit UI (5 tabs)        headless runner (same functions)
```

## The data (provided sample pack — not written by us)

| File | What it is | Used by |
|------|-----------|---------|
| `harmony-apartments-traces.jsonl` | The 20 traces. Each line: `trace_id`, `channel`, `user_input`, `retrieved_context`, `tool_calls`, `assistant_output`. The `assistant_output` values are the **"before" baseline** we score. | `evalsuite/data.py` |
| `harmony-apartments-traces.csv` | Same 20 traces with empty columns for hand notes (open-coding). Not read by code. | humans |
| `harmony-apartments-knowledge-base.md` | Ground truth: floor plans, prices, sq ft, pet policy, office hours, URL allowlist, SMS channel rules. Facts from here are hard-coded as constants in `data.py` and also passed verbatim to the bot in `bot.py`. | `evalsuite/data.py`, `evalsuite/bot.py` |
| `harmony-apartments-answer-key.jsonl` | Per-trace `expected_behavior` + `likely_pass`. Used **only** to validate the checks (TPR/TNR), never as an input to them. | `evalsuite/data.py` → `runner.py` |
| `harmonyapartmentstraces*.xlsx`, `harmonyapartmentstraces-andres.jsonl` | Your own open-coding notes / trace exports. Not referenced by the code. | humans |
| `README (2).md` | The original sample-pack readme that shipped with the data. | — |

## The eval package — `evalsuite/`

| File | Responsibility | Depends on | Depended on by |
|------|----------------|-----------|----------------|
| `__init__.py` | Marks the package; module-map docstring. | — | — |
| `data.py` | Load traces / answer key / KB. Expose `original_outputs()` (the "before" replies) and **structured KB ground truth**: `ALLOWED_URLS`, `KB_PRICES`, `KB_SQFT`, `AVAILABLE_UNITS`, `WAITLIST_UNITS`, `DOG_WEIGHT_LIMIT`, `MAX_PETS`, `SMS_CHAR_LIMIT`, … | stdlib, `python-dotenv` path only | everything else |
| `checks.py` | **Codify step.** 11 pure functions `fn(trace, text) -> (passed: bool, reason: str)`, wrapped in `Check` objects and collected in `ALL_CHECKS`. Grouped into 6 categories (`CAT_GROUNDING`, `CAT_CONSTRAINT`, `CAT_FORMATTING`, `CAT_HANDOFF`, `CAT_SAFETY`, `CAT_URL`). Deterministic — regex + set membership, no LLM. | `data.py` | `guardrail.py`, `runner.py`, `app.py` |
| `guardrail.py` | **Fix B — Enforce step.** `apply_guardrail(trace, text) -> (new_text, notes)`: (1) strip markdown, (2) drop non-allowlisted URLs, (3) if a high-risk check *still* fails, replace the whole reply with a safe canned response, (4) trim to 320 chars. `guardrail_outputs(traces, outputs)` runs it over a whole set. `PIPELINE_STEPS` / `CANNED_REPLIES` are human-readable descriptions the UI renders. | `checks.py`, `data.py` | `runner` callers, `app.py`, `cli.py` |
| `bot.py` | **Fix A — the shipped prompt change.** `BASELINE_PROMPT` (thin) vs `HARDENED_PROMPT` (explicit channel/grounding/handoff/safety rules). `generate_all(variant, model, force, progress)` calls OpenAI once per trace (temp 0), passing KB + per-turn `retrieved_context` + `tool_calls` + `user_input`. Results are cached to `cache/llm_<variant>_<model>.json`; `load_cached()` reads them back. Degrades gracefully if `openai` or the key is missing. | `data.py`, `openai`, `python-dotenv` | `app.py`, `cli.py` |
| `runner.py` | The scoring engine, UI-agnostic. `score_outputs({trace_id: reply})` → one row per trace (pass/fail, failed checks, reasons, gold label). `aggregate(rows)` → pass rate, `failures_by_category`, `failures_by_check`, and a suite-vs-answer-key confusion matrix (`tpr` = failure-detection recall, `tnr` = pass-preservation). `compare(before, after)` → deltas for the before/after view. | `checks.py`, `data.py` | `app.py`, `cli.py` |

## The front ends

| File | What it does |
|------|--------------|
| `app.py` | **Streamlit UI**, the primary deliverable. Tabs: **1 Traces** (data + KB + check catalogue, answer key behind a toggle), **2 Baseline eval** (checks on the original replies + TPR/TNR), **3 Fix A · Prompt** (shows both prompts, regenerates via OpenAI, before/after), **4 Fix B · Guardrail** (shows the pipeline + canned replies, applies it to original *or* hardened replies, per-trace before/after diff), **5 Summary** (pass rate across every variant + JSON export). Calls `runner` + `guardrail` + `bot`; `@st.cache_data` wraps scoring. |
| `cli.py` | Headless equivalent (`python cli.py`, `--fix-a`, `--model`). Prints the same aggregates. Uses the exact same `runner` / `guardrail` / `bot` functions, so CLI and UI numbers always match. |

## Config / generated / support files

| File | Notes |
|------|-------|
| `requirements.txt` | `streamlit`, `pandas`, `openai`, `python-dotenv`. |
| `.env` | Local secrets — **git-ignored**. Only `OPENAI_API_KEY` (+ optional `OPENAI_MODEL`) for Fix A. |
| `.env.example` | Template to copy to `.env`. |
| `.gitignore` | Ignores `.env`, caches, venv, editor cruft. |
| `cache/llm_baseline_gpt-4o-mini.json`, `cache/llm_hardened_gpt-4o-mini.json` | Generated by `bot.generate_all()`. `{trace_id: reply}`. Keeps screenshots reproducible and avoids re-hitting the API. Delete a file (or click *Regenerate*) to refresh. |
| `.venv/` | Local virtualenv — git-ignored. |
| `README.md` | How to run + the results / taxonomy write-up (the "short note" deliverable). |
| `EXPLANATION.md` | This file. |

## End-to-end flow (what happens on a run)

1. `data.load_traces()` reads the 20 traces; `data.original_outputs()` pulls their `assistant_output` → the **baseline** output set.
2. `runner.score_outputs(baseline)` runs all 11 `checks` on each reply → rows; `runner.aggregate()` → **7/20 pass (35%)**, failures bucketed by taxonomy category, and TPR/TNR against `answer-key.jsonl` (**93% / 100%** — the checks are trustworthy).
3. **Fix A:** `bot.generate_all("hardened")` regenerates all 20 replies with the hardened prompt (cached). Re-score → **20/20 (100%)**.
4. **Fix B:** `guardrail.guardrail_outputs(traces, baseline)` repairs the original replies with no LLM. Re-score → **20/20 (100%)**, 13 replies rewritten.
5. `runner.compare(before, after)` produces the before/after numbers the Streamlit "Fix" tabs and the Summary tab display.
