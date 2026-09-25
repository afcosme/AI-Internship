"""Harmony Apartments TRACE eval suite (Week 4 capstone).

Modules:
    data       - load traces / answer key / KB + structured KB facts
    checks     - deterministic, binary assertions (the "Codify" step)
    guardrail  - offline deterministic repair layer (Fix B)
    bot        - OpenAI leasing bot with baseline vs hardened prompt (Fix A)
    runner     - score a set of outputs against the checks + aggregate
"""
