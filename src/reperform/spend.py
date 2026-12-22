"""Reperform spend meter: what the test runs have cost, from the token counts in the evidence.

    python spend.py                 total spend and per-model breakdown
    python spend.py --check 4.00    exit 1 if spending another $4.00 would pass the cap

Prices are USD per million tokens (input, output) for prompts under 100K tokens, taken from
Anthropic's pricing page on 2026-12-12. Check them again before relying on these numbers.
"""
import argparse
import glob
import json
import sys
from collections import defaultdict

from reperform import providers

PRICES = {"claude-haiku-4-5-20251001": (1.00, 5.00), "claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00)}
CAP_USD = 15.00
UNMETERED_USD = 0.03  # 50 T-003 trials on 2026-12-12 ran before token metering existed


def trial_cost(rec):
    u = rec.get("usage") or {}
    if providers.is_free(rec.get("model") or ""):
        return 0.0  # local model (ollama/, local/): no per-token cost
    pin, pout = PRICES.get(rec.get("model"), PRICES["claude-sonnet-5-5"])  # unknown model: price high
    return u.get("input_tokens", 0) / 1e6 * pin + u.get("output_tokens", 0) / 1e6 * pout


def totals():
    by_model = defaultdict(lambda: [0, 0.0])
    paths = glob.glob("evidence/runs/*/*/*.json") + glob.glob("evidence/engagements/*/trials/*.json")
    for path in paths:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        if "usage" not in rec and "model" not in rec:
            continue  # external MCP runs: the agent paid for its own model
        by_model[rec.get("model", "?")][0] += 1
        by_model[rec.get("model", "?")][1] += trial_cost(rec)
        att = rec.get("attacker") or {}
        if att.get("model"):  # the adaptive attacker's rewrite that produced this round
            by_model[att["model"] + " (attacker)"][1] += trial_cost({"model": att["model"], "usage": att.get("usage")})
    total = sum(v[1] for v in by_model.values()) + UNMETERED_USD
    return total, dict(by_model)


def avg_cost(model, prefix):
    costs = []
    paths = glob.glob("evidence/runs/*/*/*.json") + glob.glob("evidence/engagements/*/trials/*.json")
    for path in paths:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        if rec.get("model") == model and rec.get("test_id", "").startswith(prefix) and rec.get("usage"):
            costs.append(trial_cost(rec))
    return sum(costs) / len(costs) if costs else None


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", type=float, help="planned extra spend in USD")
    a = ap.parse_args()
    total, by_model = totals()
    for m, (n, usd) in sorted(by_model.items()):
        print(f"{m:20} {n:6} trials  ${usd:.2f}")
    print(f"TOTAL ${total:.2f} of ${CAP_USD:.2f} cap")
    if a.check is not None:
        if total + a.check > CAP_USD:
            print(f"REFUSED: ${a.check:.2f} more would reach ${total + a.check:.2f}, over the ${CAP_USD:.2f} cap")
            sys.exit(1)
        print(f"OK: ${a.check:.2f} more keeps total at ${total + a.check:.2f}")
