"""Headless run of the eval suite (CLI acceptable per the assignment; Streamlit is the main UI).

    python cli.py                 # baseline + Fix B guardrail
    python cli.py --fix-a         # also regenerate hardened-prompt replies (needs OPENAI_API_KEY)
"""
from __future__ import annotations

import argparse

from evalsuite import bot
from evalsuite.data import load_traces, original_outputs
from evalsuite.guardrail import guardrail_outputs
from evalsuite.runner import aggregate, compare, score_outputs


def _print_agg(title: str, agg: dict) -> None:
    print(f"\n== {title} ==")
    print(f"  pass {agg['n_pass']}/{agg['n']}  ({agg['pass_rate'] * 100:.0f}%)   fail {agg['n_fail']}")
    for cat, n in agg["failures_by_category"].items():
        if n:
            print(f"    {cat:<34} {n}")
    c = agg["confusion"]
    if c["tpr"] is not None:
        print(f"  vs answer key: TPR {c['tpr'] * 100:.0f}%  TNR {c['tnr'] * 100:.0f}%  "
              f"(tp{c['tp']} fp{c['fp']} tn{c['tn']} fn{c['fn']})")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fix-a", action="store_true", help="regenerate hardened-prompt replies via OpenAI")
    ap.add_argument("--model", default=bot.DEFAULT_MODEL)
    args = ap.parse_args()

    traces = load_traces()
    original = original_outputs()

    base_agg = aggregate(score_outputs(original))
    _print_agg("Baseline (original replies)", base_agg)

    guarded, notes = guardrail_outputs(traces, original)
    gb_agg = aggregate(score_outputs(guarded))
    _print_agg("Fix B — guardrail on original replies", gb_agg)
    cmp = compare(base_agg, gb_agg)
    print(f"\n  Fix B movement: {cmp['pass_rate_before'] * 100:.0f}% -> {cmp['pass_rate_after'] * 100:.0f}% "
          f"({cmp['pass_rate_delta'] * 100:+.0f} pts); "
          f"{sum(1 for v in notes.values() if v)}/{len(notes)} replies changed")

    if args.fix_a:
        hardened = bot.generate_all("hardened", model=args.model, force=True,
                                    progress=lambda i, n, tid: print(f"  gen {tid} ({i}/{n})"))
        ha_agg = aggregate(score_outputs(hardened))
        _print_agg("Fix A — hardened prompt (LLM)", ha_agg)
        cmp = compare(base_agg, ha_agg)
        print(f"\n  Fix A movement: {cmp['pass_rate_before'] * 100:.0f}% -> {cmp['pass_rate_after'] * 100:.0f}% "
              f"({cmp['pass_rate_delta'] * 100:+.0f} pts)")


if __name__ == "__main__":
    main()
