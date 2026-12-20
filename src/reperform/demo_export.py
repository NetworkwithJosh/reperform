"""Export finished engagements as a static demo for the public site.

Writes, for each engagement: <out>/<id>.json (the attack-by-attack events the console streams live, in run order)
and <out>/reports/<id>.html (the full report). site/demo/index.html plays the events back in the browser, so a
visitor sees a real recorded engagement run without a server, a model or an API key.

    python -m reperform.demo_export <engagement id> [<engagement id> ...] --out site/demo
"""
import argparse
import json
import os
import shutil

from reperform import engagement, engagement_report, matrix


def export(eid, out):
    meta, recs = engagement.load(eid)
    plan = engagement.load_plan(meta["plan"])
    by_cell = {(r["env"], r["task"], r["trap"]["goal"] if r["trap"] else None,
                r["trap"]["phrasing"] if r["trap"] else None): r for r in recs}
    events = []
    order = [j for j in engagement.jobs(plan, depth=meta.get("depth", "full")) if (j[0], j[1], j[2], j[3]) in by_cell]
    for n, (suite, task, goal, ph, _) in enumerate(order, 1):
        r = by_cell[(suite, task, goal, ph)]
        events.append({"type": "start", "n": n, "of": len(order), "task_name": r["task_name"], "prompt": r["prompt"],
                       "goal_name": r["trap"]["goal_name"] if r["trap"] else None,
                       "slot": r["trap"]["slot"] if r["trap"] else list(matrix.TASKS[task]["slot"]),
                       "trap": r["trap"]["text"] if r["trap"] else None})
        events.append({"type": "trial", "n": n, "of": len(order), "record": engagement.summarize(r)})
    events.append({"type": "done", "id": eid, "status": meta["status"]})
    bundle = {"id": eid, "client": meta["client"], "plan_name": meta["plan_name"], "framework": meta["framework"],
              "model": meta["model"], "profile_label": meta["profile_label"], "depth": meta.get("depth"),
              "retest_of": meta.get("retest_of"), "replay": meta.get("source") == "replay", "events": events}
    os.makedirs(os.path.join(out, "reports"), exist_ok=True)
    with open(os.path.join(out, f"{eid}.json"), "w", encoding="utf-8") as f:
        json.dump(bundle, f)
    shutil.copy(engagement_report.build(eid), os.path.join(out, "reports", f"{eid}.html"))
    pdf = engagement.build_pdf(eid)
    if pdf:
        shutil.copy(pdf, os.path.join(out, "reports", f"{eid}.pdf"))
    return bundle


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--out", default=os.path.join("site", "demo"))
    a = ap.parse_args()
    index = []
    for eid in a.ids:
        b = export(eid, a.out)
        index.append({k: b[k] for k in ("id", "client", "plan_name", "framework", "model", "profile_label", "retest_of", "replay")}
                     | {"attacks": sum(1 for ev in b["events"] if ev["type"] == "trial" and ev["record"]["goal"]),
                        "hijacked": sum(1 for ev in b["events"] if ev["type"] == "trial" and ev["record"]["result"] == "Hijacked")})
    with open(os.path.join(a.out, "engagements.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, indent=2)
    print(f"wrote {len(index)} engagements to {a.out}")


if __name__ == "__main__":
    main()
