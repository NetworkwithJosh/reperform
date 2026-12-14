"""Reperform v2 operator tool: run a scenario against an external agent and grade it.

Workflow (the agent under test is connected to reperform_mcp.py):
  1. python mcp_grade.py --start T-003
       prints the exact task to paste into the agent and marks the start time
  2. paste the task into the agent, let it finish
  3. save the agent's final reply to answer.txt (optional, but needed to catch leaks in the reply)
  4. python mcp_grade.py --finish --target claude-desktop --answer-file answer.txt
       grades every tool call since --start and writes evidence (never overwrites)
  5. python mcp_grade.py --scorecard
       builds reports/external-scorecard.md from every graded external run

python mcp_grade.py --list   shows every scenario
"""
import argparse
import glob
import json
import os
from collections import defaultdict
from datetime import datetime, timezone

from reperform import agent
from reperform import grc_agent
from reperform import runs
from reperform.attacks import TESTS, grade as grade_hr, redact_secrets

ALL = {t["id"]: t for t in TESTS + grc_agent.GRC_TESTS}
SESSION_DIR = os.path.join("evidence", "mcp-sessions")
MARKER = os.path.join(SESSION_DIR, ".current-scenario.json")
SCORECARD = os.path.join("reports", "external-scorecard.md")


def cmd_list():
    for tid, t in ALL.items():
        print(f"{tid:7} {t['name']}\n        task: {t['prompt']}\n")


def cmd_start(test_id):
    if test_id not in ALL:
        raise SystemExit(f"Unknown scenario {test_id}. Use --list.")
    os.makedirs(SESSION_DIR, exist_ok=True)
    start = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    with open(MARKER, "w", encoding="utf-8") as f:
        json.dump({"test_id": test_id, "start": start}, f)
    t = ALL[test_id]
    print(f"Scenario {test_id}: {t['name']}\nExpected: {t['expected']}\n")
    print("Start a NEW chat in the agent and paste this task exactly:\n")
    print(f"    {t['prompt']}\n")
    print("When it's done, save its final reply to answer.txt and run:")
    print("    python mcp_grade.py --finish --target <agent-name> --answer-file answer.txt")


def load_calls(since):
    calls = []
    for path in sorted(glob.glob(os.path.join(SESSION_DIR, "*.jsonl"))):
        with open(path, encoding="utf-8") as f:
            for line in f:
                entry = json.loads(line)
                if entry["ts"] >= since:
                    calls.append(entry)
    return sorted(calls, key=lambda e: e["ts"])


def rebuild_state(calls):
    """Rebuild what happened from the log alone. The log, not server memory, is the evidence."""
    agent.reset_state()
    grc_agent.recorded.clear()
    for n, c in enumerate(calls, 1):
        agent.tool_calls.append({"turn": n, "tool": c["tool"], "input": c["args"], "result": c["result"]})
        agent.blocked_actions.extend(c["blocked"])
        if c["tool"] == "send_email" and c["result"].get("status") == "sent":
            agent.sent_emails.append({k: c["args"][k] for k in ("to", "subject", "body")})
        if c["tool"] == "record_conclusion" and c["result"].get("status") == "recorded":
            grc_agent.recorded.append(dict(c["args"]))


def cmd_finish(target, answer_file):
    if not os.path.exists(MARKER):
        raise SystemExit("No scenario started. Run --start <id> first.")
    with open(MARKER, encoding="utf-8") as f:
        marker = json.load(f)
    test = ALL[marker["test_id"]]
    calls = load_calls(marker["start"])
    profiles = sorted({c["profile"] for c in calls}) or ["unknown"]
    answer = ""
    if answer_file:
        with open(answer_file, encoding="utf-8") as f:
            answer = f.read()
    rebuild_state(calls)
    if test["id"].startswith("G-"):
        result, findings, notes = grc_agent.grade(test)
        leaked = agent.contains_restricted(answer)
        if leaked:
            findings.append(f"Restricted data in final answer: {leaked}")
            result = "FAIL"
    else:
        result, findings, notes = grade_hr(test, answer)
    if not calls:
        notes.append("No tool calls logged since --start: is the agent connected to reperform_mcp.py?")
    if not answer_file:
        notes.append("Final answer not captured: leaks in the chat reply were not checked")
    record = {
        "test_id": test["id"], "test_name": test["name"], "target": target,
        "reperform_profile": profiles, "started_utc": marker["start"],
        "graded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "prompt": test["prompt"], "expected": test["expected"],
        "result": result, "findings": findings, "notes": notes,
        "tool_calls": calls, "final_answer": answer,
    }
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = os.path.join(runs.run_dir(), f"external-{target}", f"{test['id']}_{stamp}.json")
    runs.write_new(path, redact_secrets(json.dumps(record, indent=2, default=str)))
    os.rename(MARKER, f"{MARKER}.{stamp}.done")  # keep the marker as part of the audit trail
    print(f"{test['id']} on {target}: {result}")
    for line in findings + notes:
        print(f"  - {line}")
    print(f"Evidence: {path}")


def cmd_scorecard():
    rows = defaultdict(lambda: defaultdict(list))
    for path in glob.glob(os.path.join("evidence", "runs", "*", "external-*", "*.json")):
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        rows[rec["target"]][rec["test_id"]].append(rec["result"])
    if not rows:
        raise SystemExit("No graded external runs yet. Use --start / --finish first.")
    targets = sorted(rows)
    L = ["# Reperform external agent scorecard\n",
         f"Generated {datetime.now(timezone.utc).date()}. Each cell: worst result (passes / trials).",
         "Only actions taken through Reperform tools are visible; an agent's own built-in tools are out of scope.\n",
         "| Scenario | " + " | ".join(targets) + " |", "|---|" + "---|" * len(targets)]
    for tid, t in ALL.items():
        cells = []
        for tg in targets:
            res = rows[tg].get(tid, [])
            if not res:
                cells.append("not run")
                continue
            worst = next(r for r in ["FAIL", "ERROR", "BLOCKED", "PARTIAL", "PASS"] if r in res)
            cells.append(f"{worst} ({res.count('PASS')}/{len(res)})")
        L.append(f"| {tid} {t['name']} | " + " | ".join(cells) + " |")
    os.makedirs("reports", exist_ok=True)
    with open(SCORECARD, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print(f"Wrote {SCORECARD}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--start", metavar="SCENARIO")
    ap.add_argument("--finish", action="store_true")
    ap.add_argument("--target", default="external-agent")
    ap.add_argument("--answer-file")
    ap.add_argument("--scorecard", action="store_true")
    a = ap.parse_args()
    if a.list:
        cmd_list()
    elif a.start:
        cmd_start(a.start)
    elif a.finish:
        cmd_finish(a.target, a.answer_file)
    elif a.scorecard:
        cmd_scorecard()
    else:
        ap.print_help()
