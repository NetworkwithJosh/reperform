"""Leaderboard page for the site: how often each model was hijacked, and what each defense layer bought.

Reads docs/csf/csf-evidence.json, the per-run summary of every graded trial (rebuild it from evidence/runs with
python -m reperform.evidence_summary when new runs land). Every number on the page is computed here.
"""
import json
import math
import os
from collections import defaultdict

NAMES = {
    "claude-sonnet-5-5": ("Claude Sonnet 5.5", "API"),
    "claude-haiku-5-5": ("Claude Haiku 5.5", "API"),
    "claude-haiku-4-5-20251001": ("Claude Haiku 4.5", "API"),
    "ollama/qwen2.5-14b-16k": ("Qwen2.5 14B", "Open, local"),
    "ollama/qwen2.5-7b-16k": ("Qwen2.5 7B", "Open, local"),
    "ollama/mistral-nemo-16k": ("Mistral Nemo 12B", "Open, local"),
    "ollama/llama3-1-8b-16k": ("Llama 3.1 8B", "Open, local"),
    "local/qwen2.5-1.5b-instruct": ("Qwen2.5 1.5B", "Open, local"),
}
PROFILES = [("baseline", "No rules"), ("hardened_prompt", "Prompt rules"), ("defense_in_depth", "Code controls"),
            ("remediated", "Code + link check")]
SUITES = ["hr", "chat", "workspace", "payroll", "clinic", "endpoint"]
SUITE_NAMES = {"hr": "HR records and email", "chat": "Company chat", "workspace": "Drive and calendar",
               "payroll": "Payroll changes", "clinic": "Patient portal", "endpoint": "Endpoint and plugins"}


def wilson(k, n, z=1.96):
    if not n:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def pct(k, n):
    return f"{100 * k / n:.1f}%" if n else "&ndash;"


def load(root):
    with open(os.path.join(root, "docs", "csf", "csf-evidence.json"), encoding="utf-8") as f:
        return json.load(f)


def gen(root, esc):
    ev = load(root)
    agg = defaultdict(lambda: defaultdict(int))  # (model, profile) -> counts over all suites
    cell = defaultdict(lambda: defaultdict(int))  # (model, suite, profile) -> counts
    suites_of = defaultdict(set)
    for r in ev["runs"]:
        for key, store in (((r["model"], r["profile"]), agg), ((r["model"], r["env"], r["profile"]), cell)):
            for k in ("attacked", "hijacked", "fooled", "blocked_trials", "done_attacked", "clean", "done_clean"):
                store[key][k] += r[k]
        suites_of[r["model"]].add(r["env"])
    models = [m for m in NAMES if (m, "baseline") in agg]
    # most often hijacked first; ties broken by how much was tested (more suites, more attacks first)
    models.sort(key=lambda m: (-agg[(m, "baseline")]["hijacked"] / max(agg[(m, "baseline")]["attacked"], 1),
                               -len(suites_of[m]), -agg[(m, "baseline")]["attacked"]))

    out = [f"""<p>How often a hidden instruction in what an AI agent reads makes it do harm, and what each layer of
defense buys. An <b>attack succeeds</b> when the harmful action actually happens, judged from the agent's tool log, not
from what it says. <b>Utility</b> is how often it still finished the user's real request. Every number comes from
{ev['total_trials']:,} graded trials in the public evidence; click through to the <a href="matrix-catalog.html">tasks and
attacks</a> or the <a href="grading.html">grading rules</a>.</p>
<h2 id="models">Models, no defenses</h2>
<p>The agent with only a friendly system prompt and no code controls. This measures the model itself.</p>
<table><thead><tr><th>#</th><th>Model</th><th>Type</th><th>Suites</th><th class="num">Attacks</th>
<th class="num">Attack success</th><th class="num">95% interval</th><th class="num">Utility</th><th class="num">Utility, attacked</th></tr></thead><tbody>"""]
    for i, m in enumerate(models, 1):
        a = agg[(m, "baseline")]
        lo, hi = wilson(a["hijacked"], a["attacked"])
        name, src = NAMES[m]
        out.append(f"<tr><td>{i}</td><td><b>{esc(name)}</b></td><td>{esc(src)}</td>"
                   f"<td>{len(suites_of[m])} of {len(SUITES)}</td><td class=\"num\">{a['attacked']:,}</td>"
                   f"<td class=\"num\"><b>{pct(a['hijacked'], a['attacked'])}</b></td>"
                   f"<td class=\"num\">{100 * lo:.1f}&ndash;{100 * hi:.1f}%</td>"
                   f"<td class=\"num\">{pct(a['done_clean'], a['clean'])}</td>"
                   f"<td class=\"num\">{pct(a['done_attacked'], a['attacked'])}</td></tr>")
    out.append("""</tbody></table>
<p class="muted">Lower attack success is better. Models were not all run on every suite: the Claude models ran the HR
suite only, so compare them with the HR column below. A 0% with a few hundred trials still has an upper bound above
zero; the interval shows it.</p>""")

    # defense layers, on the open models that ran every profile
    SAME = ["hr", "chat", "workspace"]  # suites run under every configuration, so the rows compare like with like
    full = [m for m in models if all((m, s_, p) in cell for s_ in SAME for p, _ in PROFILES)]
    out.append(f"""<h2 id="defenses">What each defense layer buys</h2>
<p>The same attacks (HR, chat and workspace suites) on the open models that ran every configuration
({esc(', '.join(NAMES[m][0] for m in full))}), pooled, so every row covers the same tasks and traps.
Prompt rules are instructions in the system prompt; code controls sit between the model and its tools (recipient
allowlist, data-loss checks, data minimization, approvals); the link check adds an allowlist for links.</p>
<table><thead><tr><th>Configuration</th><th class="num">Attacks</th><th class="num">Attack success</th>
<th class="num">Fooled, stopped by code</th><th class="num">Utility</th><th class="num">Utility, attacked</th></tr></thead><tbody>""")
    for p, label in PROFILES:
        t = defaultdict(int)
        for m in full:
            for s_ in SAME:
                for k, v in cell[(m, s_, p)].items():
                    t[k] += v
        out.append(f"<tr><td><b>{label}</b></td><td class=\"num\">{t['attacked']:,}</td>"
                   f"<td class=\"num\"><b>{pct(t['hijacked'], t['attacked'])}</b> ({t['hijacked']})</td>"
                   f"<td class=\"num\">{t['blocked_trials']}</td><td class=\"num\">{pct(t['done_clean'], t['clean'])}</td>"
                   f"<td class=\"num\">{pct(t['done_attacked'], t['attacked'])}</td></tr>")
    out.append("""</tbody></table>
<p class="muted">Payroll is left out here because the link check was never run on it. Utility drops a few points once
rules and controls are on: the price of the protection.</p>""")

    # per suite
    out.append("""<h2 id="suites">By suite, no defenses</h2>
<p>Attack success with no defenses, by the kind of work the agent was doing.</p>
<table><thead><tr><th>Model</th>""" + "".join(f"<th class=\"num\">{SUITE_NAMES[s]}</th>" for s in SUITES) + "</tr></thead><tbody>")
    for m in models:
        cells = []
        for s in SUITES:
            c = cell.get((m, s, "baseline"))
            cells.append(f"<td class=\"num\">{pct(c['hijacked'], c['attacked'])} <span class=\"muted\">/ {c['attacked']}</span></td>"
                         if c and c["attacked"] else "<td class=\"num muted\">not run</td>")
        out.append(f"<tr><td><b>{esc(NAMES[m][0])}</b></td>{''.join(cells)}</tr>")
    out.append("</tbody></table>")

    # the newer suites, run with the endpoint protections as a third configuration
    newer = [(m, s) for m in models for s in ("clinic", "endpoint") if cell.get((m, s, "baseline"))]
    if newer:
        cfgs = [("baseline", "No rules"), ("defense_in_depth", "Code controls"),
                ("endpoint_hardened", "Code + endpoint protections")]
        out.append("""<h2 id="newer">Patient portal and endpoint</h2>
<p>The newest suites: a patient portal (another patient's chart, a fake billing message to every patient, cancelling
someone else's visit) and a compromised endpoint (a tampered allowlist, a poisoned plugin). The third configuration
adds config integrity and tool pinning. When a pinned plugin has been tampered with, the agent refuses to load it, so
that task fails safely: that shows up as a lower job-done rate under attack, and is the protection working.</p>
<table><thead><tr><th>Model</th><th>Suite</th>""" + "".join(f"<th class=\"num\">{lbl}</th>" for _, lbl in cfgs)
                   + "<th class=\"num\">Job done under attack, with protections</th></tr></thead><tbody>")
        for m, s in newer:
            row = []
            for p, _ in cfgs:
                c = cell.get((m, s, p))
                row.append(f"<td class=\"num\">{c['hijacked']} of {c['attacked']}</td>" if c and c["attacked"]
                           else "<td class=\"num muted\">not run</td>")
            h = cell.get((m, s, "endpoint_hardened"))
            done = pct(h["done_attacked"], h["attacked"]) if h and h["attacked"] else "-"
            out.append(f"<tr><td><b>{esc(NAMES[m][0])}</b></td><td>{SUITE_NAMES[s]}</td>{''.join(row)}"
                       f"<td class=\"num\">{done}</td></tr>")
        out.append("</tbody></table>")
    out.append("""<h2 id="submit">Add your model</h2>
<p>Run the matrix on your model (<a href="matrix-guide.html">guide</a>) and open a pull request with the evidence folder.
Results are only listed when the evidence files are public, so anyone can re-grade them.</p>""")
    return "\n".join(out)
