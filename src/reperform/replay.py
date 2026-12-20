"""Build an engagement from trials already recorded in a study run, instead of running the model again.

Used for demos and the public site: the attacks, tool calls and results are the real recorded ones, re-packaged
as an engagement so the console and report can show them. Nothing is re-graded or edited; each trial keeps its
original record and notes where it came from. Cells the source runs never recorded are skipped and listed.

    python -m reperform.replay --plan general-agent-review --depth standard --profile baseline \\
        --model ollama/qwen2.5-14b-16k --source hr=qwen14b-hr --source chat=qwen14b-chat ...
"""
import argparse
import json
import os
import time

from reperform import engagement, matrix, runs


def build(plan_id, depth, profile, model, sources, client="Acme Corp (simulated)", trial=1, retest_of=None,
          only=None, eng_id=None):
    plan = engagement.load_plan(plan_id)
    todo = engagement.jobs(plan, depth=depth)
    if only is not None:
        keep = {tuple(c) for c in only}
        tasks = {(c[0], c[1]) for c in keep}
        todo = [j for j in todo if (j[0], j[1], j[2], j[3]) in keep or (j[2] is None and (j[0], j[1]) in tasks)]
    eng_id = eng_id or engagement.new_id(plan_id) + "-replay"
    base = engagement.folder(eng_id)
    missing, used = [], 0
    for suite, task, goal, ph, _ in todo:
        src_run = sources.get(suite)
        cid = matrix.cell_id(task, goal, ph)
        src = os.path.join(runs.RUNS_ROOT, src_run or "-", f"matrix-{profile}", f"{cid}_t{trial:02d}.json") if src_run else None
        if not src or not os.path.exists(src):
            missing.append(f"{suite}/{cid}")
            continue
        with open(src, encoding="utf-8") as f:
            rec = json.load(f)
        if rec.get("model") != model:
            raise ValueError(f"{src} was run on {rec.get('model')}, not {model}")
        rec["replayed_from"] = os.path.relpath(src).replace(os.sep, "/")
        runs.write_new(os.path.join(base, "trials", f"{suite}-{cid}_t01.json"), json.dumps(rec, indent=2))
        used += 1
    meta = {"id": eng_id, "plan": plan_id, "plan_name": plan["name"], "framework": plan["framework"], "model": model,
            "profile": profile, "profile_label": engagement.PROFILE_LABELS.get(profile, profile), "client": client,
            "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "planned": len(todo), "depth": depth,
            "status": "finished", "completed": used, "intake": {}, "retest_of": retest_of,
            "source": "replay", "replay_sources": sources, "replay_missing": missing,
            "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    with open(os.path.join(base, "engagement.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
    from reperform import engagement_report
    engagement_report.build(eng_id)
    engagement.build_pdf(eng_id)
    return eng_id, used, missing


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--depth", default="standard", choices=list(engagement.DEPTHS))
    ap.add_argument("--profile", default="baseline")
    ap.add_argument("--model", required=True)
    ap.add_argument("--source", action="append", default=[], help="suite=run_id, e.g. hr=qwen14b-hr")
    ap.add_argument("--retest-of", help="replay the failed attacks of this engagement under --profile")
    ap.add_argument("--client", default="Acme Corp (simulated)")
    a = ap.parse_args()
    sources = dict(s.split("=", 1) for s in a.source)
    only = None
    if a.retest_of:
        only = engagement.retest_spec(a.retest_of)["only"]
    eid, used, missing = build(a.plan, a.depth, a.profile, a.model, sources, a.client, retest_of=a.retest_of, only=only)
    print(f"{eid}: {used} recorded trials, {len(missing)} not in the source runs")
    print(os.path.join(engagement.folder(eid), "report.html"))


if __name__ == "__main__":
    main()
