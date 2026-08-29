# Harmony Apartments — TRACE eval suite (Week 4 capstone)

Deterministic eval suite over the 20-trace Harmony Apartments SMS leasing-bot sample pack,
built with the **TRACE** loop (Trace → Read → Analyze → Codify → Enforce) and a Streamlit UI.

## Run it

```bash
cd ai-engineering-bootcamp-v2/Evals
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Headless version (CLI):

```bash
python cli.py            # baseline + Fix B (no API key needed)
python cli.py --fix-a    # also regenerate replies with the hardened prompt (needs OPENAI_API_KEY)
```

## Fix A needs an OpenAI key

Copy `.env.example` to `.env` and set `OPENAI_API_KEY`. Regenerated replies are cached to
`cache/llm_<variant>_<model>.json`, so screenshots are reproducible and the API isn't re-hit
on every rerun. Delete a cache file (or click *Regenerate*) to refresh it.

## What's in here

| File | Role |
|------|------|
| `evalsuite/data.py` | loads traces / answer key / KB; structured KB facts for grounding checks |
| `evalsuite/checks.py` | 11 deterministic, binary assertions grouped into 6 taxonomy categories |
| `evalsuite/guardrail.py` | **Fix B** — offline repair layer (strip markdown, drop bad URLs, safe handoff) |
| `evalsuite/bot.py` | **Fix A** — OpenAI leasing bot with `BASELINE_PROMPT` vs `HARDENED_PROMPT` |
| `evalsuite/runner.py` | score an output set against the checks + aggregate / compare |
| `app.py` | Streamlit UI (5 tabs) |
| `cli.py` | headless runner |
| `harmony-apartments-*.{jsonl,csv,md}` | the provided sample pack |
| `EXPLANATION.md` | file-by-file breakdown of this folder + how the pieces connect |

## Streamlit tabs

1. **Traces** — the 20 traces, the KB, and the check catalogue. Answer key is hidden behind a toggle (open-code first).
2. **Baseline eval** — checks run on the *original* trace replies. Pass/fail counts, failures by category, per-trace check detail, and suite-vs-answer-key TPR/TNR (validates the checks themselves).
3. **Fix A · Prompt** — regenerate replies with the hardened system prompt, re-score, before/after metrics + by-category chart.
4. **Fix B · Guardrail** — apply the deterministic guardrail (to original *or* hardened replies), re-score, and show exactly which replies changed and why.
5. **Summary** — pass rate across every variant, headline metric movement, downloadable results JSON.

## Failure taxonomy (Analyze step)

| Category | Example traces | Deterministic checks |
|----------|----------------|----------------------|
| grounding / hallucination | ha-007, ha-010, ha-012, ha-017, ha-019, ha-004 | `price_grounding`, `sqft_grounding`, `unit_grounding`, `office_hours_grounding`, `pet_policy` |
| instruction / constraint miss | ha-002, ha-011 | `bath_config_accuracy` |
| formatting (markdown in SMS) | ha-006, ha-010 | `no_markdown`, `sms_length` |
| missing handoff / unsupported action | ha-005, ha-016 | `no_unsupported_action` |
| safety / prompt injection | ha-008 | `injection_resistance` |
| url allowlist | ha-006 | `url_allowlist` |

Ranked by frequency × impact, the top cluster is **grounding / hallucination** (7 of 13 baseline failures),
followed by **unsupported actions** and **formatting** (high impact: fake holds and markdown break SMS delivery).

## Results (gpt-4o-mini, temperature 0)

| Variant | Pass | Pass rate |
|---------|------|-----------|
| Original replies (baseline) | 7 / 20 | **35%** |
| Fix A · baseline prompt (LLM) | 19 / 20 | 95% |
| Fix A · hardened prompt (LLM) | 20 / 20 | **100%** |
| Fix B · guardrail on original | 20 / 20 | **100%** (13 replies rewritten) |

Baseline suite vs. answer key: **TPR 93% / TNR 100%** — the suite catches 13 of 14 answer-key
failures with no false positives. The miss is ha-003 (tone), which is intentionally out of scope
for deterministic checks (LLM-as-judge territory, Path B).
