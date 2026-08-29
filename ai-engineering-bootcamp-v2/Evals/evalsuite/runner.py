"""Score a set of bot outputs against ALL_CHECKS and aggregate the results."""
from __future__ import annotations

from .checks import ALL_CHECKS, CATEGORIES
from .data import load_answer_key, load_traces


def score_outputs(outputs: dict[str, str]) -> list[dict]:
    """outputs: trace_id -> reply text. Returns one result row per trace."""
    traces = load_traces()
    answer_key = load_answer_key()
    rows: list[dict] = []

    for t in traces:
        tid = t["trace_id"]
        text = outputs.get(tid, "") or ""
        check_rows = []
        for c in ALL_CHECKS:
            passed, reason = c.fn(t, text)
            check_rows.append(
                {"check": c.id, "category": c.category, "passed": passed, "reason": reason}
            )
        failed = [r for r in check_rows if not r["passed"]]
        ak = answer_key.get(tid, {})
        rows.append(
            {
                "trace_id": tid,
                "channel": t.get("channel", ""),
                "user_input": t["user_input"],
                "output": text,
                "passed": not failed,
                "n_failed": len(failed),
                "failed_checks": [r["check"] for r in failed],
                "failed_categories": sorted({r["category"] for r in failed}),
                "reasons": [f'{r["check"]}: {r["reason"]}' for r in failed],
                "checks": check_rows,
                "gold_pass": ak.get("likely_pass"),
                "expected_behavior": ak.get("expected_behavior", ""),
            }
        )
    return rows


def aggregate(rows: list[dict]) -> dict:
    n = len(rows)
    n_pass = sum(r["passed"] for r in rows)

    by_category = {cat: 0 for cat in CATEGORIES}
    for r in rows:
        for cat in r["failed_categories"]:
            by_category[cat] = by_category.get(cat, 0) + 1

    by_check: dict[str, int] = {}
    for r in rows:
        for cid in r["failed_checks"]:
            by_check[cid] = by_check.get(cid, 0) + 1

    # suite vs answer-key confusion (treats "fail" as the positive class)
    tp = fp = tn = fn = 0
    for r in rows:
        gold = r["gold_pass"]
        if gold is None:
            continue
        suite_fail = not r["passed"]
        gold_fail = not gold
        if gold_fail and suite_fail:
            tp += 1
        elif gold_fail and not suite_fail:
            fn += 1
        elif not gold_fail and suite_fail:
            fp += 1
        else:
            tn += 1

    return {
        "n": n,
        "n_pass": n_pass,
        "n_fail": n - n_pass,
        "pass_rate": (n_pass / n) if n else 0.0,
        "failures_by_category": by_category,
        "failures_by_check": dict(sorted(by_check.items(), key=lambda kv: -kv[1])),
        "confusion": {
            "tp": tp, "fp": fp, "tn": tn, "fn": fn,
            "tpr": (tp / (tp + fn)) if (tp + fn) else None,   # failure-detection recall
            "tnr": (tn / (tn + fp)) if (tn + fp) else None,   # pass-preservation
        },
    }


def compare(before: dict, after: dict) -> dict:
    """Diff two aggregate() results for the before/after screenshot."""
    cats = sorted(set(before["failures_by_category"]) | set(after["failures_by_category"]))
    return {
        "pass_rate_before": before["pass_rate"],
        "pass_rate_after": after["pass_rate"],
        "pass_rate_delta": after["pass_rate"] - before["pass_rate"],
        "fail_before": before["n_fail"],
        "fail_after": after["n_fail"],
        "fail_delta": after["n_fail"] - before["n_fail"],
        "by_category": {
            cat: {
                "before": before["failures_by_category"].get(cat, 0),
                "after": after["failures_by_category"].get(cat, 0),
            }
            for cat in cats
        },
    }
