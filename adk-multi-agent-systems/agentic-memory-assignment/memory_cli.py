"""
CLI for the durable memory store.

The point of this file is the cross-session proof:

    # session 1 (one process)
    python memory_cli.py set --user demo --key preferred_name \
        --value "Andres" --kind preference --confidence 0.95

    # ...process exits...

    # session 2 (a brand-new process, nothing shared in memory)
    python memory_cli.py get --user demo --key preferred_name
    -> Andres

`set` runs through the write gate by default. Use --force to store a raw
value without gating (handy for showing what the gate would have blocked).

    python memory_cli.py prove        # runs both halves for you
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from memory_store import JsonMemoryStore
from write_gate import MemoryCandidate, passes_write_gate


def _store(args) -> JsonMemoryStore:
    return JsonMemoryStore(args.store)


def cmd_set(args) -> int:
    cand = MemoryCandidate(key=args.key, value=args.value, kind=args.kind, confidence=args.confidence)
    if not args.force:
        ok, reason = passes_write_gate(cand)
        if not ok:
            print(f"BLOCKED by write gate: {reason}", file=sys.stderr)
            return 2
    rec = _store(args).memory_replace(
        args.user, cand.key, cand.value,
        kind=cand.kind, confidence=cand.confidence, source=args.source,
    )
    print(f"saved  {args.user}/{cand.key} = {rec['value']!r}  ({rec['kind']}, conf={rec['confidence']})")
    return 0


def cmd_get(args) -> int:
    val = _store(args).memory_get(args.user, args.key, full=args.full)
    if val is None:
        print(f"(no memory for {args.user}/{args.key})")
        return 1
    print(json.dumps(val, indent=2) if args.full else val)
    return 0


def cmd_list(args) -> int:
    mems = _store(args).memory_list(args.user)
    if not mems:
        print(f"(no memories for {args.user})")
        return 0
    for key, rec in sorted(mems.items()):
        print(f"{key:24}  {rec['value']!r}  [{rec['kind']}, conf={rec['confidence']}, src={rec['source']}, {rec['updated_at']}]")
    return 0


def cmd_forget(args) -> int:
    ok = _store(args).forget(args.user, args.key)
    print("forgotten" if ok else "(nothing to forget)")
    return 0 if ok else 1


def cmd_audit(args) -> int:
    for entry in _store(args).audit_tail(args.n):
        print(json.dumps(entry))
    return 0


def cmd_prove(args) -> int:
    """Write in this process, then read back from a fresh Python process."""
    py = sys.executable
    here = Path(__file__).resolve()
    user, key, value = "prove_demo", "coffee_order", "oat flat white, no sugar"
    store_opt = ["--store", str(args.store)] if args.store else []  # top-level opt goes before the subcommand

    print("── session 1: writing in this process ──", flush=True)
    subprocess.run([py, str(here), *store_opt, "set", "--user", user, "--key", key,
                    "--value", value, "--kind", "preference", "--confidence", "0.95"], check=True)

    print("\n── session 2: a brand-new process reads it back ──", flush=True)
    out = subprocess.run([py, str(here), *store_opt, "get", "--user", user, "--key", key],
                         check=True, capture_output=True, text=True)
    sys.stdout.write(out.stdout)

    got = out.stdout.strip()
    print()
    if got == value:
        print(f"PASS — session 2 recalled {got!r} with no shared memory, no restated input.")
        return 0
    print(f"FAIL — expected {value!r}, got {got!r}")
    return 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Durable memory store CLI")
    p.add_argument("--store", default=None, help="path to the JSON store (default: data/memory_store.json)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("set", help="upsert a memory (gated unless --force)")
    s.add_argument("--user", required=True)
    s.add_argument("--key", required=True)
    s.add_argument("--value", required=True)
    s.add_argument("--kind", default="preference", choices=["preference", "project_fact", "scratch"])
    s.add_argument("--confidence", type=float, default=0.9)
    s.add_argument("--source", default="cli")
    s.add_argument("--force", action="store_true", help="skip the write gate")
    s.set_defaults(func=cmd_set)

    g = sub.add_parser("get", help="read one memory")
    g.add_argument("--user", required=True)
    g.add_argument("--key", required=True)
    g.add_argument("--full", action="store_true", help="print the full record, not just the value")
    g.set_defaults(func=cmd_get)

    l = sub.add_parser("list", help="list all memories for a user")
    l.add_argument("--user", required=True)
    l.set_defaults(func=cmd_list)

    f = sub.add_parser("forget", help="delete one memory")
    f.add_argument("--user", required=True)
    f.add_argument("--key", required=True)
    f.set_defaults(func=cmd_forget)

    a = sub.add_parser("audit", help="show the tail of the audit log")
    a.add_argument("-n", type=int, default=20)
    a.set_defaults(func=cmd_audit)

    pr = sub.add_parser("prove", help="write here, read back from a fresh process")
    pr.set_defaults(func=cmd_prove)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
