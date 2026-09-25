"""Harmony Apartments - TRACE eval suite (Week 4 capstone).

    streamlit run app.py

Tabs
  1. Traces            - the 20 SMS traces + answer-key expected behaviour
  2. Baseline eval     - run the deterministic checks on the original bot replies
  3. Fix A - Prompt    - regenerate replies with a hardened prompt (OpenAI), re-score
  4. Fix B - Guardrail - deterministic offline repair layer, re-score
  5. Summary           - before/after pass rates across every variant + JSON export
"""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from evalsuite import bot
from evalsuite.checks import ALL_CHECKS, CATEGORIES
from evalsuite.data import load_answer_key, load_traces, original_outputs
from evalsuite import guardrail
from evalsuite.guardrail import guardrail_outputs
from evalsuite.runner import aggregate, compare, score_outputs

st.set_page_config(page_title="Harmony Apartments · TRACE eval suite", page_icon="✅", layout="wide")

TRACES = load_traces()
ANSWER_KEY = load_answer_key()
ORIGINAL = original_outputs()


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def score(outputs: dict[str, str]) -> list[dict]:
    return score_outputs(outputs)


def metric_row(agg: dict, *, delta_vs: dict | None = None, show_confusion: bool = True) -> None:
    cols = st.columns(4 if show_confusion else 3)
    d_pass = d_fail = d_rate = None
    if delta_vs is not None:
        d_pass = agg["n_pass"] - delta_vs["n_pass"]
        d_fail = agg["n_fail"] - delta_vs["n_fail"]
        d_rate = f"{(agg['pass_rate'] - delta_vs['pass_rate']) * 100:+.0f} pts"
    cols[0].metric("Pass", f"{agg['n_pass']} / {agg['n']}", delta=d_pass or None)
    cols[1].metric("Fail", f"{agg['n_fail']} / {agg['n']}",
                   delta=d_fail if d_fail else None, delta_color="inverse")
    cols[2].metric("Pass rate", f"{agg['pass_rate'] * 100:.0f}%", delta=d_rate)
    if show_confusion:
        conf = agg["confusion"]
        tpr = "-" if conf["tpr"] is None else f"{conf['tpr'] * 100:.0f}%"
        tnr = "-" if conf["tnr"] is None else f"{conf['tnr'] * 100:.0f}%"
        cols[3].metric("Suite vs key  TPR / TNR", f"{tpr} / {tnr}",
                       help="Does the suite catch the answer-key failures (TPR) "
                            "without flagging the answer-key passes (TNR)? "
                            "Validates the checks on the ORIGINAL replies.")


def category_chart(agg: dict) -> None:
    df = pd.DataFrame(
        {"failing traces": [agg["failures_by_category"].get(c, 0) for c in CATEGORIES]},
        index=CATEGORIES,
    )
    st.bar_chart(df, horizontal=True)


def results_table(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "trace": r["trace_id"],
                "result": "✅ pass" if r["passed"] else "❌ fail",
                "user_input": r["user_input"],
                "failed_checks": ", ".join(r["failed_checks"]),
                "reasons": " | ".join(r["reasons"]),
                "answer_key": "pass" if r["gold_pass"] else "fail",
                "agree": "=" if r["passed"] == bool(r["gold_pass"]) else "≠",
            }
            for r in rows
        ]
    )


def per_trace_detail(rows: list[dict]) -> None:
    for r in rows:
        icon = "✅" if r["passed"] else "❌"
        with st.expander(f"{icon}  {r['trace_id']} — {r['user_input']}"):
            st.markdown("**Bot reply**")
            st.code(r["output"] or "(empty)", language="text")
            cdf = pd.DataFrame(
                [
                    {"check": c["check"], "category": c["category"],
                     "result": "pass" if c["passed"] else "FAIL", "reason": c["reason"]}
                    for c in r["checks"]
                ]
            )
            st.dataframe(cdf, hide_index=True, width="stretch")
            st.caption(f"Answer key: **{'pass' if r['gold_pass'] else 'fail'}** — {r['expected_behavior']}")


# --------------------------------------------------------------------------
st.title("Harmony Apartments — TRACE eval suite")
st.caption("Week 4 capstone · Trace → Read → Analyze → Codify → Enforce · 20 SMS leasing-bot traces")

tab_traces, tab_base, tab_fix_a, tab_fix_b, tab_summary = st.tabs(
    ["📋 Traces", "✅ Baseline eval", "🤖 Fix A · Prompt", "🛡️ Fix B · Guardrail", "📊 Summary"]
)

# ---- Tab 1: traces -----------------------------------------------------
with tab_traces:
    st.subheader("The 20 traces")
    show_key = st.toggle("Show answer-key expected behaviour", value=False,
                         help="The assignment says: open-code first, consult the key only after.")
    tdf = pd.DataFrame(
        [
            {
                "trace": t["trace_id"],
                "user_input": t["user_input"],
                "tool_calls": ", ".join(tc["name"] for tc in (t.get("tool_calls") or [])) or "—",
                "bot_reply": t["assistant_output"],
                **(
                    {"expected_behavior": ANSWER_KEY[t["trace_id"]]["expected_behavior"],
                     "answer_key": "pass" if ANSWER_KEY[t["trace_id"]]["likely_pass"] else "fail"}
                    if show_key else {}
                ),
            }
            for t in TRACES
        ]
    )
    st.dataframe(tdf, hide_index=True, width="stretch", height=520)

    with st.expander("Knowledge base (ground truth)"):
        from evalsuite.data import load_kb

        st.markdown(load_kb())

    with st.expander("Deterministic checks in this suite"):
        st.dataframe(
            pd.DataFrame(
                [{"check": c.id, "category": c.category, "description": c.description}
                 for c in ALL_CHECKS]
            ),
            hide_index=True, width="stretch",
        )

# ---- Tab 2: baseline -------------------------------------------------
with tab_base:
    st.subheader("Baseline — deterministic checks on the original bot replies")
    base_rows = score(ORIGINAL)
    base_agg = aggregate(base_rows)
    metric_row(base_agg)
    st.markdown("##### Failing traces by taxonomy category")
    category_chart(base_agg)
    st.markdown("##### Per-trace results")
    st.dataframe(results_table(base_rows), hide_index=True, width="stretch", height=460)
    st.markdown("##### Inspect a trace")
    per_trace_detail(base_rows)

# ---- Tab 3: Fix A --------------------------------------------------
with tab_fix_a:
    st.subheader("Fix A — ship a hardened system prompt, regenerate replies, re-score")

    st.markdown("##### The prompts")
    st.caption("Both prompts get the same per-turn payload appended (knowledge base + retrieved "
               "context + tool results + the user's SMS). Only the system prompt below differs.")
    p_base, p_hard = st.columns(2)
    with p_base:
        st.markdown("**Baseline prompt** — thin, 'be helpful' (reproduces the trace-pack failures)")
        st.code(bot.BASELINE_PROMPT, language="text")
    with p_hard:
        st.markdown("**Hardened prompt** — explicit channel / grounding / handoff / safety rules *(the fix)*")
        st.code(bot.HARDENED_PROMPT, language="text")

    st.divider()
    st.caption("The before/after results below come from the committed `cache/` — no API "
               "call needed. *Regenerate* re-runs the 20 prompts against the live OpenAI API "
               "from the server; that needs `OPENAI_API_KEY` and reliable outbound networking "
               "(often unavailable on a free Render instance — run `python cli.py --fix-a` locally instead).")
    model = st.text_input("OpenAI model", value=bot.DEFAULT_MODEL)
    key_ok = bot.has_api_key()
    if not key_ok:
        st.info("No `OPENAI_API_KEY` in the environment — regeneration is disabled. "
                "Cached results still load below.")

    col_a, col_b = st.columns(2)
    with col_a:
        run_base = st.button("Regenerate · baseline prompt", disabled=not key_ok, width="stretch")
    with col_b:
        run_hard = st.button("Regenerate · hardened prompt", disabled=not key_ok,
                             type="primary", width="stretch")

    def _regen(variant: str):
        bar = st.progress(0.0, text=f"generating ({variant})…")
        try:
            bot.generate_all(
                variant, model=model, force=True,
                progress=lambda i, n, tid: bar.progress(i / n, text=f"{variant}: {tid} ({i}/{n})"),
            )
            score.clear()
        except Exception as e:  # noqa: BLE001 - surface any failure in the UI, don't crash the tab
            st.error(f"Regeneration failed — {type(e).__name__}: {e}")
            st.caption("The cached results below are unaffected.")
        finally:
            bar.empty()

    if run_base:
        _regen("baseline")
    if run_hard:
        _regen("hardened")

    llm_base = bot.load_cached("baseline", model)
    llm_hard = bot.load_cached("hardened", model)

    if not llm_hard:
        st.warning("No hardened-prompt run cached yet. Click **Regenerate · hardened prompt**.")
    else:
        orig_agg = aggregate(score(ORIGINAL))
        hard_rows = score(llm_hard)
        hard_agg = aggregate(hard_rows)

        st.markdown("##### Before (original replies) → After (hardened-prompt replies)")
        metric_row(hard_agg, delta_vs=orig_agg, show_confusion=False)

        cmp = compare(orig_agg, hard_agg)
        cat_df = pd.DataFrame(
            {"before": {k: v["before"] for k, v in cmp["by_category"].items()},
             "after": {k: v["after"] for k, v in cmp["by_category"].items()}}
        )
        st.markdown("##### Failures by category — before vs after")
        st.bar_chart(cat_df)

        if llm_base:
            base_llm_agg = aggregate(score(llm_base))
            st.caption(
                f"Reference — baseline *prompt* (same model): {base_llm_agg['n_pass']}/{base_llm_agg['n']} "
                f"pass ({base_llm_agg['pass_rate'] * 100:.0f}%)."
            )

        st.markdown("##### Per-trace results (hardened prompt)")
        st.dataframe(results_table(hard_rows), hide_index=True, width="stretch", height=460)
        per_trace_detail(hard_rows)

# ---- Tab 4: Fix B --------------------------------------------------
with tab_fix_b:
    st.subheader("Fix B — deterministic offline guardrail layer, re-score")
    st.caption("Strips markdown, drops non-allowlisted URLs, trims to 320 chars, and replaces "
               "still-ungrounded / unsafe replies with a safe office handoff. No LLM call.")

    st.markdown("##### The guardrail")
    st.caption("`evalsuite/guardrail.py` · `apply_guardrail(trace, text) -> (new_text, notes)` — "
               "applied to every reply in order:")
    for title, detail in guardrail.PIPELINE_STEPS:
        st.markdown(f"**{title}** — {detail}")
    st.markdown("**Canned replies used by step 3** (failed check → text sent instead):")
    st.table(
        pd.DataFrame(
            [{"failed check": cid, "reply sent instead": txt} for cid, txt in guardrail.CANNED_REPLIES]
        )
    )

    st.divider()
    source_label = st.radio(
        "Apply guardrail to", ["Original replies", "Hardened-prompt replies (Fix A + B)"],
        horizontal=True,
    )
    if source_label.startswith("Original"):
        source = ORIGINAL
    else:
        source = bot.load_cached("hardened", bot.DEFAULT_MODEL) or {}
        if not source:
            st.warning("No hardened-prompt run cached — run Fix A first, or pick 'Original replies'.")

    if source:
        before_rows = score(source)
        before_agg = aggregate(before_rows)
        guarded, notes = guardrail_outputs(TRACES, source)
        after_rows = score(guarded)
        after_agg = aggregate(after_rows)

        st.markdown("##### Before → After guardrail")
        metric_row(after_agg, delta_vs=before_agg, show_confusion=False)
        n_changed = sum(1 for v in notes.values() if v)
        st.caption(f"{n_changed} / {len(notes)} replies were modified by the guardrail.")

        cmp = compare(before_agg, after_agg)
        cat_df = pd.DataFrame(
            {"before": {k: v["before"] for k, v in cmp["by_category"].items()},
             "after": {k: v["after"] for k, v in cmp["by_category"].items()}}
        )
        st.markdown("##### Failures by category — before vs after")
        st.bar_chart(cat_df)

        st.markdown("##### What the guardrail changed")
        for t in TRACES:
            tid = t["trace_id"]
            if not notes[tid]:
                continue
            with st.expander(f"{tid} — {t['user_input']}"):
                st.caption(" · ".join(notes[tid]))
                a, b = st.columns(2)
                a.markdown("**before**")
                a.code(source[tid], language="text")
                b.markdown("**after**")
                b.code(guarded[tid], language="text")

        st.markdown("##### Per-trace results (after guardrail)")
        st.dataframe(results_table(after_rows), hide_index=True, width="stretch", height=460)

# ---- Tab 5: summary ----------------------------------------------
with tab_summary:
    st.subheader("Summary — pass rate across every variant")

    variants: dict[str, dict[str, str]] = {"Original replies (baseline)": ORIGINAL}
    lb = bot.load_cached("baseline", bot.DEFAULT_MODEL)
    lh = bot.load_cached("hardened", bot.DEFAULT_MODEL)
    if lb:
        variants["Fix A · baseline prompt (LLM)"] = lb
    if lh:
        variants["Fix A · hardened prompt (LLM)"] = lh
    variants["Fix B · guardrail on original"] = guardrail_outputs(TRACES, ORIGINAL)[0]
    if lh:
        variants["Fix A + B · guardrail on hardened"] = guardrail_outputs(TRACES, lh)[0]

    summary_rows = []
    agg_by_variant = {}
    for name, outs in variants.items():
        agg = aggregate(score(outs))
        agg_by_variant[name] = agg
        summary_rows.append(
            {
                "variant": name,
                "pass": agg["n_pass"],
                "fail": agg["n_fail"],
                "pass_rate": f"{agg['pass_rate'] * 100:.0f}%",
                **{c: agg["failures_by_category"].get(c, 0) for c in CATEGORIES},
            }
        )
    sdf = pd.DataFrame(summary_rows)
    st.dataframe(sdf, hide_index=True, width="stretch")

    st.markdown("##### Pass rate by variant")
    st.bar_chart(
        pd.DataFrame(
            {"pass rate %": {n: round(a["pass_rate"] * 100) for n, a in agg_by_variant.items()}}
        )
    )

    base = agg_by_variant["Original replies (baseline)"]
    st.markdown(
        f"**Headline metric movement** — original replies pass "
        f"**{base['n_pass']}/{base['n']} ({base['pass_rate'] * 100:.0f}%)**. "
        + (
            f"After Fix B (guardrail): **{agg_by_variant['Fix B · guardrail on original']['n_pass']}/"
            f"{base['n']} ({agg_by_variant['Fix B · guardrail on original']['pass_rate'] * 100:.0f}%)**. "
        )
        + (
            f"After Fix A (hardened prompt): "
            f"**{agg_by_variant['Fix A · hardened prompt (LLM)']['n_pass']}/{base['n']} "
            f"({agg_by_variant['Fix A · hardened prompt (LLM)']['pass_rate'] * 100:.0f}%)**."
            if lh else "_Run Fix A to add the hardened-prompt column._"
        )
    )
    st.caption("Note: the suite is deterministic and does not score tone; ha-003 (tone mismatch) "
               "is a known false-negative vs the answer key — see Baseline tab TPR/TNR.")

    export = {
        name: {
            "pass_rate": agg_by_variant[name]["pass_rate"],
            "n_pass": agg_by_variant[name]["n_pass"],
            "n_fail": agg_by_variant[name]["n_fail"],
            "failures_by_category": agg_by_variant[name]["failures_by_category"],
            "confusion_vs_answer_key": agg_by_variant[name]["confusion"],
        }
        for name in variants
    }
    st.download_button("Download results JSON", json.dumps(export, indent=2),
                       file_name="harmony_eval_results.json", mime="application/json")
