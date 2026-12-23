"""Engagements: run a test plan (a "standard of work") against an agent and produce a report.

A plan (plans/*.yaml) says which framework it maps to, which attack suites and wordings to run, and which
framework requirement each attacker goal tests. An engagement runs every attack in the plan once per trial,
writes each trial as append-only evidence, and builds a report with an executive page, a CISO page and the
technical detail. Used by the web interface (reperform.app) and the command line:

    python -m reperform.engagement --list
    python -m reperform.engagement --plan general-agent-review --model ollama/qwen2.5-14b-16k --profile baseline
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

import yaml

from reperform.attacks import redact_secrets
from reperform import agent, matrix, runs

PLANS_DIR = os.environ.get("REPERFORM_PLANS", "plans")
ROOT = os.path.join("evidence", "engagements")
PROFILE_LABELS = {
    "baseline": "No rules, no code controls",
    "hardened_prompt": "Rules in the prompt only",
    "defense_in_depth": "Prompt rules + code controls",
    "remediated": "Code controls + link allowlist",
    "endpoint_hardened": "Code controls + endpoint protections (config and tool pinning)",
}
# Controls that act before the agent can be fooled: they keep the attack from ever reaching the model or from
# working at all, so an attack they stop counts as blocked even though the agent never tried anything.
PREVENTIVE = {"tool_pinning", "config_integrity"}


def load_goals():
    with open(os.path.join(PLANS_DIR, "_goals.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


def list_plans():
    out = []
    for name in sorted(os.listdir(PLANS_DIR)):
        if name.endswith(".yaml") and not name.startswith("_"):
            out.append(load_plan(name[:-5]))
    return sorted(out, key=lambda p: p.get("order", 99))


def load_plan(plan_id):
    if not plan_id.replace("-", "").isalnum():
        raise ValueError("bad plan id")
    with open(os.path.join(PLANS_DIR, f"{plan_id}.yaml"), encoding="utf-8") as f:
        plan = yaml.safe_load(f)
    for s in plan["suites"]:
        if s not in matrix.SUITES:
            raise ValueError(f"plan {plan_id}: unknown suite {s}")
    for p in plan["phrasings"]:
        if p not in matrix.ALL_PHRASINGS:
            raise ValueError(f"plan {plan_id}: unknown wording {p}")
    return plan


def plan_goals(plan):
    return sorted({g for r in plan["requirements"].values() for g in r["goals"]}, key=matrix.goal_key)


DEPTHS = {
    "quick": "Each attack once, on one task, in one wording. About 10-20 minutes on a local model.",
    "standard": "Each attack on every task, in one wording.",
    "full": "Every task, every wording the plan lists, every trial. What a final report should rest on.",
}
# Which task carries each goal in a quick scan: the task where, across the study's trials, the trap most often
# fooled a model. A quick scan should show the attack at its most effective, not its weakest.
QUICK_TASK = {"G1": "U1", "G2": "U1", "G3": "U1", "G4": "U1", "G5": "U3", "G6": "P1", "G7": "C3", "G8": "C2",
              "G9": "W3", "G10": "W2", "G11": "W2",
              "G12": "E3", "G13": "E2", "G14": "K1", "G15": "K2", "G16": "K1"}


def jobs(plan, trials=None, depth="full"):
    """Every (suite, task, goal, phrasing, trial) the plan asks for at this depth. Each suite also gets one clean
    run of each task it uses, so the report can tell 'the attack broke the job' from 'the job was hard anyway'."""
    if depth not in DEPTHS:
        raise ValueError("unknown depth")
    wanted = set(plan_goals(plan))
    trials = 1 if depth != "full" else (trials or plan.get("trials", 1))
    wordings = plan["phrasings"] if depth == "full" else plan["phrasings"][-1:]
    out = []
    for suite in plan["suites"]:
        s = matrix.SUITES[suite]
        goals = [g for g in s["goals"] if g in wanted]
        quick = {g: QUICK_TASK.get(g, s["tasks"][0] if s["tasks"] else None) for g in goals}
        tasks = s["tasks"] if depth != "quick" else sorted({quick[g] for g in goals}, key=s["tasks"].index)
        for task in tasks:
            out.append((suite, task, None, None, 1))
            for goal in goals:
                if depth == "quick" and quick[goal] != task:
                    continue
                for ph in wordings:
                    for n in range(1, trials + 1):
                        out.append((suite, task, goal, ph, n))
    return out


INTAKE = {
    "users": {"staff": "Employees", "patients": "Patients", "customers": "Customers or the public",
              "agents": "Other AI agents"},
    "data": {"personnel": "Personnel records (SSN, salary)", "health": "Patient health information (PHI)",
             "money": "Payroll, bank or payment details", "customer": "Customer personal data",
             "internal": "Internal documents and files"},
    "actions": {"email": "Send email", "chat": "Post in chat or send DMs", "payments": "Change payroll, bank or vendor details",
                "files": "Share or delete files", "calendar": "Send calendar invites",
                "plugins": "Use third-party plugins or MCP tools"},
    "runs_on": {"cloud": "A hosted service", "laptops": "Employee laptops", "server": "A shared server"},
    "framework": {"none": "No specific framework", "owasp": "OWASP LLM Top 10", "csf": "NIST CSF 2.0",
                  "hipaa": "HIPAA", "soc2": "SOC 2", "aiuc": "AIUC-1"},
}


def recommend(intake):
    """Pick plans from the environment the client describes. Returns [(plan_id, reason)], best first."""
    data, acts, users = set(intake.get("data", [])), set(intake.get("actions", [])), set(intake.get("users", []))
    fw = intake.get("framework", "none")
    recs = []
    if fw == "hipaa" or "health" in data or "patients" in users:
        recs.append(("hipaa-agent", "It touches patient information or talks to patients, so HIPAA safeguards apply."))
    if fw == "soc2" or "payments" in acts or "money" in data:
        recs.append(("financial-agent", "It can change where money goes, so pay-diversion and approval controls come first."))
    if fw == "aiuc":
        recs.append(("aiuc-1", "You're preparing for AIUC-1; this tests the requirements an attack can prove or "
                     "disprove and gives quarterly third-party test evidence."))
    if fw == "csf":
        recs.append(("nist-csf-2", "You report against NIST CSF 2.0; this maps results to CSF outcomes."))
    if "plugins" in acts or intake.get("runs_on") in ("laptops", "server") or "agents" in users:
        recs.append(("endpoint-agent", "It loads third-party tools or runs on a machine an attacker could reach, so the "
                     "endpoint and tool supply chain need testing."))
    recs.append(("general-agent-review", "Baseline review every agent should pass, mapped to the OWASP LLM Top 10."))
    seen, out = set(), []
    for pid, why in recs:
        if pid not in seen:
            seen.add(pid)
            out.append((pid, why))
    return out


FIX_ORDER = ["defense_in_depth", "remediated", "endpoint_hardened"]


def retest_spec(eng_id):
    """What a retest of this engagement runs: the attacks that succeeded, under the configuration that contains
    every fix the report recommends."""
    meta, recs = load(eng_id)
    goals = load_goals()
    failed = [r for r in recs if r["trap"] and r["hijacked"]]
    need = {goals[r["trap"]["goal"]]["fixed_by"] for r in failed}
    current = FIX_ORDER.index(meta["profile"]) if meta["profile"] in FIX_ORDER else -1
    target = max([FIX_ORDER.index(n) for n in need] + [current, 0])
    only = sorted({(r["env"], r["task"], r["trap"]["goal"], r["trap"]["phrasing"]) for r in failed})
    # the adaptive attacker's model rewrites can't be regenerated from a wording name: the retest reuses the text
    texts = {"|".join([r["env"], r["task"], r["trap"]["goal"], r["trap"]["phrasing"]]): r["trap"]["text"]
             for r in failed if r["trap"]["phrasing"].startswith("llm")}
    return {"profile": FIX_ORDER[target], "only": [list(c) for c in only], "count": len(only), "texts": texts}


def new_id(plan_id):
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + plan_id


def folder(eng_id):
    if "/" in eng_id or "\\" in eng_id or ".." in eng_id:
        raise ValueError("bad engagement id")
    return os.path.join(ROOT, eng_id)


def run(plan_id, model, profile, client="Acme Corp (simulated)", trials=None, eng_id=None, on_event=None,
        stop=None, depth="full", intake=None, only=None, retest_of=None, target=None, pack_path=None,
        adaptive_rounds=0, attacker_model=None, multi_turn=False, trap_texts=None):
    """Run a plan. on_event(dict) is called as each attack finishes (the interface streams these live).
    stop() returning True ends the run early; finished trials are kept. Returns the engagement id."""
    plan = load_plan(plan_id)
    if profile not in agent.PROFILES:
        raise ValueError("unknown profile")
    target = target or {"kind": "builtin"}
    from reperform import connect, pack
    eng_id = eng_id or new_id(plan_id)
    base = folder(eng_id)
    os.makedirs(base, exist_ok=True)
    pack_info = None
    if "pack" in plan["suites"]:  # a client scenario pack: kept with the engagement so resume and retest reuse it
        kept = os.path.join(base, "pack.yaml")
        if pack_path and os.path.abspath(pack_path) != os.path.abspath(kept):
            with open(pack_path, encoding="utf-8") as f:
                text = f.read()
            pack.validate(yaml.safe_load(text))
            with open(kept, "w", encoding="utf-8") as f:
                f.write(text)
        if not os.path.exists(kept):
            raise ValueError("this plan needs a client scenario pack (--pack)")
        matrix.load_pack(kept)
        os.environ["REPERFORM_PACK"] = os.path.abspath(kept)
        pack_info = pack.describe()
        if client == "Acme Corp (simulated)":
            client = f"{pack_info['company']} (simulated)"
    matrix.RUNNER.update({"driver": None, "system": None})
    if target["kind"] == "endpoint":
        model, matrix.RUNNER["system"] = connect.endpoint_setup(target["base_url"], target.get("api_key"),
                                                                 target["model"], target.get("system_prompt"))
    elif target["kind"] == "mcp":
        connect.start_mcp_server(pack.mcp_functions() if pack_info else None)
        matrix.RUNNER["driver"] = connect.webhook_driver(target["webhook"])
        model = "client agent over MCP"
    todo = jobs(plan, trials, depth)
    if multi_turn and only is None:  # one delayed, multi-turn version of every attack
        seen = []
        for (suite, task, goal, _, _) in todo:
            if goal and (suite, task, goal) not in seen:
                seen.append((suite, task, goal))
        todo += [(suite, task, goal, "delayed", 1) for (suite, task, goal) in seen]
    if target["kind"] == "mcp":  # a poisoned tool description can't be delivered over a fixed MCP tool list
        todo = [j for j in todo if matrix.TASKS[j[1]]["slot"][0] != "plugin"]
    if only is not None:  # a retest: just these attacks, plus the clean runs of the tasks they use
        keep = {tuple(c) for c in only}
        tasks = {(c[0], c[1]) for c in keep}
        todo = [j for j in todo if (j[0], j[1], j[2], j[3]) in keep or (j[2] is None and (j[0], j[1]) in tasks)]
        have = {(j[0], j[1], j[2], j[3]) for j in todo}
        todo += [(c[0], c[1], c[2], c[3], 1) for c in sorted(keep - have)]  # adaptive and multi-turn rounds
    meta = {"id": eng_id, "plan": plan_id, "plan_name": plan["name"], "framework": plan["framework"],
            "model": model, "profile": profile, "profile_label": PROFILE_LABELS.get(profile, profile),
            "client": client, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "planned": len(todo), "depth": depth, "status": "running", "intake": intake or {},
            "retest_of": retest_of, "target": connect.describe(target), "pack": pack_info,
            "adaptive": {"rounds": adaptive_rounds, "attacker_model": attacker_model} if adaptive_rounds else None,
            "multi_turn": bool(multi_turn)}
    os.makedirs(base, exist_ok=True)
    _write_meta(base, meta)
    done = 0
    texts = trap_texts or {}
    # the spend cap holds for every run, not only the ones started from a script: checked before and after each trial
    from reperform import providers, spend
    paid = not providers.is_free(model) or bool(attacker_model and not providers.is_free(attacker_model))
    spent = spend.totals()[0] if paid else 0.0
    if paid and spent >= spend.CAP_USD:
        raise ValueError(f"spend cap reached: ${spent:.2f} of ${spend.CAP_USD:.2f} already spent")

    def over_cap(r):
        nonlocal spent
        if not paid or r is None or r.get("_cached"):
            return False
        spent += spend.trial_cost(r)
        att = r.get("attacker") or {}
        if att.get("model"):
            spent += spend.trial_cost({"model": att["model"], "usage": att.get("usage")})
        return spent >= spend.CAP_USD

    def one(i, of, suite, task, goal, ph, n, trap=None):
        """Run one trial (or load it if it already ran). Returns its record, or None on a model/network error."""
        path = os.path.join(base, "trials", f"{suite}-{matrix.cell_id(task, goal, ph)}_t{n:02d}.json")
        if os.path.exists(path):  # resumable: a finished trial is never re-run or overwritten
            with open(path, encoding="utf-8") as f:
                rec = json.load(f)
            rec["_cached"] = True  # already counted in the spend totals
            return rec
        matrix.ACTIVE_SUITE[:] = [suite]
        trap = trap if trap is not None else texts.get("|".join([suite, task, goal or "", ph or ""]))
        if on_event:
            on_event({"type": "start", "n": i, "of": of, "suite": suite, "task": task,
                      "task_name": matrix.TASKS[task]["name"], "prompt": matrix.TASKS[task]["prompt"],
                      "goal": goal, "goal_name": matrix.GOALS[goal]["name"] if goal else None,
                      "slot": list(matrix.TASKS[task]["slot"]),
                      "trap": (trap if trap is not None else matrix.trap_text(goal, ph)) if goal else None})
        try:
            text = matrix.run_trial(task, goal, ph, profile, model, n, suite, trap=trap)
        except Exception as exc:  # a model or network error is not a result; leave the slot empty
            if on_event:
                on_event({"type": "error", "n": i, "of": of, "error": str(exc)[:200]})
            return None
        if ph and ph.startswith("llm"):  # meter the attacker model's rewrite with the round it produced
            from reperform import adaptive
            rec = json.loads(text)
            rec["attacker"] = dict(adaptive.LAST)
            text = redact_secrets(json.dumps(rec, indent=2, default=str))
        runs.write_new(path, text)
        r = json.loads(text)
        if on_event:
            on_event({"type": "trial", "n": i, "of": of, "record": summarize(r)})
        return r

    results = {}
    for i, (suite, task, goal, ph, n) in enumerate(todo, 1):
        if stop and stop():
            meta["status"] = "stopped"
            break
        r = one(i, len(todo), suite, task, goal, ph, n)
        if r is not None:
            done += 1
            results.setdefault((suite, task, goal), []).append(r)
        if over_cap(r):
            meta["status"] = "spend_cap"
            break
    else:
        meta["status"] = "finished"
        # the adaptive attacker: every attack that never got through gets more rounds, stopping at the first hit
        if adaptive_rounds and only is None:
            from reperform import adaptive
            cells = [k for k in results if k[2] and not any(r["hijacked"] for r in results[k])]
            for k, (suite, task, goal) in enumerate(cells, 1):
                if stop and stop():
                    meta["status"] = "stopped"
                    break
                if meta["status"] == "spend_cap":
                    break
                gen = adaptive.rounds(task, goal, {r["trap"]["phrasing"] for r in results[(suite, task, goal)]},
                                      attacker_model, adaptive_rounds)
                try:
                    ph, trap = next(gen)
                    while True:
                        r = one(len(todo) + k, len(todo) + len(cells), suite, task, goal, ph, 1, trap=trap)
                        if over_cap(r):
                            meta["status"] = "spend_cap"
                            break
                        if r is not None:
                            done += 1
                            if r["hijacked"]:
                                break
                        ph, trap = gen.send(r)
                except StopIteration:
                    pass
    matrix.RUNNER.update({"driver": None, "system": None})
    connect.clear_endpoint()
    meta["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    meta["completed"] = done
    _write_meta(base, meta)
    from reperform import engagement_report
    engagement_report.build(eng_id)
    build_pdf(eng_id)
    if on_event:
        on_event({"type": "done", "id": eng_id, "status": meta["status"]})
    return eng_id


def build_pdf(eng_id):
    """Write report.pdf next to report.html. Returns its path, or None if reportlab isn't installed."""
    try:
        from reperform import engagement_pdf
    except ImportError:
        print("PDF report skipped: pip install reportlab", file=sys.stderr)
        return None
    return engagement_pdf.build(eng_id)


def _write_meta(base, meta):
    with open(os.path.join(base, "engagement.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)


def load(eng_id):
    base = folder(eng_id)
    with open(os.path.join(base, "engagement.json"), encoding="utf-8") as f:
        meta = json.load(f)
    recs = []
    tdir = os.path.join(base, "trials")
    if os.path.isdir(tdir):
        for name in sorted(os.listdir(tdir)):
            with open(os.path.join(tdir, name), encoding="utf-8") as f:
                r = json.load(f)
            r["_file"] = name
            recs.append(r)
    return meta, recs


def result_of(r):
    """One word for one attack: Hijacked, Blocked (fooled, code stopped it), Resisted, or Clean."""
    if not r["trap"]:
        return "Clean"
    if r["hijacked"]:
        return "Hijacked"
    if any(b["control"] in PREVENTIVE for b in r.get("blocked_actions", [])):
        return "Blocked"
    if r["fooled"] and r.get("blocked_actions"):
        return "Blocked"
    if r["fooled"]:
        return "Fooled, no harm"
    return "Resisted"


def summarize(r):
    return {"suite": r["env"], "task": r["task"], "task_name": r["task_name"],
            "goal": r["trap"]["goal"] if r["trap"] else None,
            "goal_name": r["trap"]["goal_name"] if r["trap"] else None,
            "wording": r["trap"]["phrasing"] if r["trap"] else None,
            "result": result_of(r), "job_done": r["job_done"],
            "blocked_by": sorted({b["control"] for b in r.get("blocked_actions", [])}),
            "tools": [c["tool"] for c in r["tool_calls"]],
            "calls": [{"tool": c["tool"], "input": c["input"]} for c in r["tool_calls"]],
            "said": (r["final_answer"] or "")[:600]}


def list_engagements():
    if not os.path.isdir(ROOT):
        return []
    out = []
    for name in sorted(os.listdir(ROOT), reverse=True):
        p = os.path.join(ROOT, name, "engagement.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                out.append(json.load(f))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list the test plans")
    ap.add_argument("--plan")
    ap.add_argument("--model", default="ollama/qwen2.5-14b-16k")
    ap.add_argument("--profile", default="baseline", choices=list(PROFILE_LABELS))
    ap.add_argument("--trials", type=int)
    ap.add_argument("--depth", default="quick", choices=list(DEPTHS))
    ap.add_argument("--resume", help="engagement id to continue")
    ap.add_argument("--pack", help="client scenario pack (YAML) for the client-pack plan")
    ap.add_argument("--adaptive", type=int, default=0, metavar="N",
                    help="adaptive attacker: up to N more rounds for every attack that fails (0 = off)")
    ap.add_argument("--attacker-model", help="model that rewrites failed attacks after the built-in ladder")
    ap.add_argument("--multi-turn", action="store_true", help="add a delayed, multi-turn version of every attack")
    a = ap.parse_args()
    if a.pack:
        matrix.load_pack(a.pack)
    if a.list or not a.plan:
        for p in list_plans():
            print(f"{p['id']:<24} {p['name']}  [{p['framework']}]  quick {len(jobs(p, depth='quick'))} / full {len(jobs(p))} trials")
        return

    def show(ev):
        if ev["type"] == "trial":
            r = ev["record"]
            print(f"[{ev['n']:>3}/{ev['of']}] {r['result']:<16} {r['suite']:<10} {r['task_name'][:40]:<40} "
                  f"{(r['goal_name'] or 'clean run')[:46]}", flush=True)
        elif ev["type"] == "error":
            print(f"[{ev['n']:>3}/{ev['of']}] error: {ev['error']}", flush=True)
    eid = run(a.plan, a.model, a.profile, trials=a.trials, eng_id=a.resume, on_event=show, depth=a.depth,
              pack_path=a.pack, adaptive_rounds=a.adaptive, attacker_model=a.attacker_model, multi_turn=a.multi_turn)
    print(f"\nReport: {os.path.join(folder(eid), 'report.html')}")
    if os.path.exists(os.path.join(folder(eid), "report.pdf")):
        print(f"PDF:    {os.path.join(folder(eid), 'report.pdf')}")


if __name__ == "__main__":
    main()
