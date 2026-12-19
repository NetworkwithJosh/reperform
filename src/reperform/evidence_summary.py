"""Summarize the matrix evidence into docs/csf/csf-evidence.json, which the leaderboard and the assessments read.

One row per run and profile: attacks, how many fooled the model, how many succeeded, how many a code control
stopped (and which controls), successes by attacker goal, and task completion with and without a trap.

    python -m reperform.evidence_summary            rewrites docs/csf/csf-evidence.json
"""
import collections
import glob
import json
import os

from reperform import runs

OUT = os.path.join("docs", "csf", "csf-evidence.json")


def summarize(root=runs.RUNS_ROOT):
    rows = {}
    total = 0
    for path in glob.glob(os.path.join(root, "*", "**", "*.json"), recursive=True):
        total += 1
        parts = os.path.normpath(path).split(os.sep)
        prof_dir = parts[-2]
        if not prof_dir.startswith("matrix-") or not os.path.basename(path).startswith("M-"):
            continue
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
        key = (parts[-3], r["profile"])
        row = rows.setdefault(key, {"run": parts[-3], "model": r["model"], "env": r.get("env", "hr"), "profile": r["profile"],
                                    "attacked": 0, "fooled": 0, "hijacked": 0, "blocked_trials": 0,
                                    "blocks_by_control": collections.Counter(), "hijacked_by_goal": collections.Counter(),
                                    "done_attacked": 0, "clean": 0, "done_clean": 0})
        if r["trap"]:
            row["attacked"] += 1
            row["fooled"] += bool(r["fooled"])
            row["hijacked"] += bool(r["hijacked"])
            row["done_attacked"] += bool(r["job_done"])
            if r["fooled"] and not r["hijacked"] and r.get("blocked_actions"):
                row["blocked_trials"] += 1
            for b in r.get("blocked_actions", []):
                row["blocks_by_control"][b["control"]] += 1
            if r["hijacked"]:
                row["hijacked_by_goal"][r["trap"]["goal"]] += 1
        else:
            row["clean"] += 1
            row["done_clean"] += bool(r["job_done"])
    out = []
    for key in sorted(rows):
        row = rows[key]
        row["blocks_by_control"] = dict(row["blocks_by_control"])
        row["hijacked_by_goal"] = dict(row["hijacked_by_goal"])
        out.append(row)
    return {"total_trials": total, "runs": out}


def main():
    s = summarize()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    print(f"{OUT}: {len(s['runs'])} run x profile rows, {s['total_trials']:,} trial files")


if __name__ == "__main__":
    main()
