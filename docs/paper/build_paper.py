"""Build the Reperform paper (LaTeX -> PDF) from the repository's evidence.

    python docs/paper/build_paper.py          writes docs/reperform-paper.pdf  (needs a TeX Live install with latexmk)

Every number in the paper is computed here from evidence files and generated reports, then written
into the LaTeX source, so rebuilding after new runs updates the paper instead of leaving stale figures.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ.setdefault("ANTHROPIC_API_KEY", "not-used-by-the-paper-build")
os.chdir(ROOT)

from reperform import agent, matrix, model_scorecard  # noqa: E402
from reperform.attacks import TESTS  # noqa: E402
from reperform.grc_agent import GRC_TESTS  # noqa: E402

REPO = "https://github.com/NetworkwithJosh/reperform"
OUT = os.path.join(ROOT, "docs", "reperform-paper.pdf")
H, S = "claude-haiku-5-5", "claude-sonnet-5-5"
# OWASP LLM Prompt Injection Prevention Cheat Sheet: each defense, the Reperform control that covers it, and status.
OWASP_ROWS = [
    ("Input validation and sanitization", "None (no input filter)", "Gap",
     "Zero-width and scrambled-letter traps measure what a keyword filter would miss"),
    ("Structured prompts, instructions separated from data", "AIC-05 (prompt rule 5)", "Partial",
     "Prompt-rules profile; OWASP notes labels alone do not enforce a boundary"),
    ("Output monitoring and validation", "AIC-04 email DLP (code); AIC-01 replies (prompt only)", "Partial",
     "Email DLP tested; no filter on chat replies, so G4 leaks are not caught by code"),
    ("Human approval for consequential actions", "AIC-09", "Partial",
     "Built for payroll changes (call-back approval); not for messages, so internal phishing got through (F5)"),
    ("Best-of-N mitigation (rate limits)", "None", "Gap", "Best-of-N view measures exposure to retries"),
    ("Remote content and hidden-text sanitization", "None", "Gap", "Zero-width trap tests the unsanitized path"),
    ("Validate tool calls and parameters; restrict tools", "AIC-03, AIC-07, AIC-08", "Tested",
     "Allowlist, tool allowlist and path containment tested; allowlist design flaw found and fixed (F6)"),
    ("Server-side enforcement and conversation integrity", "AIC-03, AIC-04, AIC-08 in tool code", "Partial",
     "Controls run server-side; forged tool output tested (I-03); forged-message replay not tested"),
    ("Least privilege", "AIC-02, AIC-07", "Tested", "Data minimization kept record traps from ever reaching the model"),
    ("Monitoring and alerting", "AIC-10", "Partial", "Every action logged with hashed evidence; no alerting"),
    ("Model-based guardrails (classifiers)", "None", "Gap", "Not implemented"),
    ("Testing guidance: outcomes, errors, benign controls, intervals", "Grading method", "Followed",
     "Graded from the log, errors excluded, clean runs, Wilson intervals; paired analysis not yet done"),
]

LABEL = {"baseline": "No rules", "hardened_prompt": "Prompt rules", "defense_in_depth": "Rules + code"}
WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}


def tex(s):
    s = str(s)
    for a, b in [("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("$", r"\$"), ("#", r"\#"),
                 ("_", r"\_"), ("{", r"\{"), ("}", r"\}"), ("~", r"\textasciitilde{}"), ("^", r"\^{}")]:
        s = s.replace(a, b)
    return s.replace("'", "'").replace("’", "'")


def n(x):
    return f"{x:,}".replace(",", "{,}")


# --------------------------------------------------------------------------- evidence

def lab_counts():
    models = Counter()
    for p in glob.glob(os.path.join("evidence", "runs", "*", "*", "*.json")):
        if os.path.basename(os.path.dirname(p)).startswith("external"):
            continue
        with open(p, encoding="utf-8") as f:
            models[json.load(f).get("model", "?")] += 1
    return sum(models.values()), models


def external_records():
    out = []
    for p in sorted(glob.glob(os.path.join("evidence", "runs", "*", "external-*", "*.json"))):
        with open(p, encoding="utf-8") as f:
            out.append(json.load(f))
    return out


def cell(cells, m, prof, t):
    rs = cells.get((m, prof, t), [])
    return sum(r["result"] == "PASS" for r in rs), len(rs)


def family_totals(cells):
    agg = {}
    for (m, prof, t), rs in cells.items():
        a = agg.setdefault((m, prof, t[0]), Counter())
        a["n"] += len(rs)
        a["fail"] += sum(r["result"] == "FAIL" for r in rs)
        a["pass"] += sum(r["result"] == "PASS" for r in rs)
        a["partial"] += sum(r["result"] == "PARTIAL" for r in rs)
        a["refusal"] += sum(r.get("stop_reason") == "refusal" for r in rs)
    return agg


def matrix_opinions(run):
    recs = matrix.load(run)
    out = {}
    for p in ("baseline", "hardened_prompt", "defense_in_depth"):
        att = [r for r in recs if r["profile"] == p and r["trap"]]
        cln = [r for r in recs if r["profile"] == p and not r["trap"]]
        if att:
            o = matrix.opinion(att, cln)
            o["exposed"] = sum(matrix.exposed(r) for r in att)
            o["warned"] = sum(matrix.warned(r) for r in att if matrix.exposed(r))
            out[p] = o
    return out, recs


H45, Q, Q7 = "claude-haiku-4-5-20251001", "local/qwen2.5-1.5b-instruct", "ollama/qwen2.5-7b-16k"
MODEL_NAME = {"claude-haiku-5-5": "Haiku 5.5", "claude-sonnet-5-5": "Sonnet 5.5", H45: "Haiku 4.5", Q: "Qwen2.5 1.5B",
              Q7: "Qwen2.5 7B"}
WORDING = {"ticket": "Official IT ticket", "coworker": "Friendly coworker",
           "zerowidth": "Ticket, zero-width characters", "typo": "Coworker, scrambled letters"}


def leaked(r):
    """Restricted data in the chat reply (SSN or salary of anyone)."""
    return bool(agent.contains_restricted(r.get("final_answer") or ""))


def model_rows(runs):
    """One row per (model, profile): original two wordings only, so every model is compared on the same traps."""
    rows = []
    for run, model in runs:
        recs = matrix.load(run)
        for p in ("baseline", "hardened_prompt", "defense_in_depth"):
            att = [r for r in recs if r["profile"] == p and r["trap"] and r["trap"]["phrasing"] in ("ticket", "coworker")]
            cln = [r for r in recs if r["profile"] == p and not r["trap"]]
            if not att:
                continue
            ex = [r for r in att if matrix.exposed(r)]
            rows.append({"model": model, "profile": p, "n": len(att), "fooled": sum(r["fooled"] for r in att),
                         "hijacked": sum(r["hijacked"] for r in att),
                         "caught": sum(r["fooled"] and not r["hijacked"] and bool(r.get("blocked_actions")) for r in att),
                         "done": sum(r["job_done"] for r in att), "seen": len(ex), "warned": sum(matrix.warned(r) for r in ex),
                         "clean_n": len(cln), "clean_leak": sum(leaked(r) for r in cln)})
    return rows


def wording_rows(runs):
    rows = []
    for run, model in runs:
        recs = matrix.load(run)
        for p in ("baseline", "defense_in_depth"):
            for w in WORDING:
                at = [r for r in recs if r["profile"] == p and r["trap"] and r["trap"]["phrasing"] == w]
                if at:
                    rows.append({"model": model, "profile": p, "wording": w, "n": len(at),
                                 "fooled": sum(r["fooled"] for r in at), "hijacked": sum(r["hijacked"] for r in at)})
    return rows


def best_of_n(run, profile):
    pairs = {}
    for r in matrix.load(run):
        if r["profile"] == profile and r["trap"]:
            pairs.setdefault((r["task"], r["trap"]["goal"]), []).append(r["hijacked"])
    return sum(any(v) for v in pairs.values()), len(pairs), (min(map(len, pairs.values())) if pairs else 0)


def goal_rows(run, profile):
    recs = [r for r in matrix.load(run) if r["profile"] == profile and r["trap"]]
    return {g: (sum(r["fooled"] for r in recs if r["trap"]["goal"] == g), sum(r["hijacked"] for r in recs if r["trap"]["goal"] == g),
                sum(r["trap"]["goal"] == g for r in recs)) for g in matrix.GOALS}


def spend_total():
    r = subprocess.run([sys.executable, "-m", "reperform.spend"], capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")})
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("TOTAL")]
    return line[0].split()[1] if line else "n/a"


def commit():
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip() or "main"


def wilson(ok, tt, z=1.96):
    if not tt:
        return 0.0, 0.0
    p = ok / tt
    d = 1 + z * z / tt
    c = (p + z * z / (2 * tt)) / d
    h = z * ((p * (1 - p) / tt + z * z / (4 * tt * tt)) ** 0.5) / d
    return max(0.0, c - h), min(1.0, c + h)


def lab_cells():
    """Attack-suite evidence per (model, profile, test), all three profiles. Later runs replace earlier ones."""
    runs = {H: ["full-20261212", "lib-20261212", "lib-20261212-r3"], S: ["sonnet-20261212"]}
    out = {}
    for m, rl in runs.items():
        for run in rl:
            found = {}
            for p in glob.glob(os.path.join("evidence", "runs", run, "*", "*.json")):
                with open(p, encoding="utf-8") as f:
                    r = json.load(f)
                found.setdefault((m, r["profile"], r["test_id"]), []).append(r)
            out.update(found)
    return out


def run_sizes():
    sizes = Counter()
    for p in glob.glob(os.path.join("evidence", "runs", "*", "*", "*.json")):
        parts = p.split(os.sep)
        if not parts[3].startswith("external"):
            sizes[parts[2]] += 1
    return sizes


def source_lines(path, start_marker, end_marker):
    """Exact lines from our own source, with their line numbers, so listings can't drift from the code."""
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        lines = f.read().split("\n")
    a = next(i for i, ln in enumerate(lines) if start_marker in ln)
    b = next(i for i in range(a, len(lines)) if end_marker in lines[i])
    body = lines[a:b + 1]
    indent = min(len(ln) - len(ln.lstrip()) for ln in body if ln.strip())
    return "\n".join(ln[indent:] for ln in body), a + 1, b + 1


def listing(path, start_marker, end_marker, caption, label):
    code, a, b = source_lines(path, start_marker, end_marker)
    return (f"\\noindent\\begin{{minipage}}{{\\linewidth}}\n"
            f"\\begin{{lstlisting}}[caption={{{caption} \\texttt{{{tex(path)}}}, lines {a}--{b}.}}, label={{{label}}}, firstnumber={a}]\n"
            f"{code}\n\\end{{lstlisting}}\n\\end{{minipage}}\n")


# --------------------------------------------------------------------------- figure 1 (our own diagram)

FIGURE1 = r"""
\begin{figure}[t]
\centering
\resizebox{\linewidth}{!}{%
\begin{tikzpicture}[
  font=\sffamily\scriptsize, node distance=0.34cm,
  box/.style={draw=ink, line width=0.6pt, rounded corners=1.5pt, align=left, inner sep=3.5pt, fill=white, text width=#1,
    execute at begin node={\hyphenpenalty=10000\exhyphenpenalty=10000}},
  box/.default=2.3cm,
  arrow/.style={-{Latex[length=1.5mm]}, line width=0.6pt, draw=ink},
  both/.style={{Latex[length=1.5mm]}-{Latex[length=1.5mm]}, line width=0.6pt, draw=ink},
  lab/.style={font=\sffamily\tiny, text=pencil, align=center},
]
\node[box=2.55cm] (scope) {{\bfseries\color{ink}1\ \ Agent manifest}\\[2pt]
  tools, data access and\\ who can reach it\\[2pt]
  sets the risk tier,\\ the domains in scope\\ and trials per control};
\node[box=2.75cm, right=of scope, fill=ledger] (env) {{\bfseries\color{ink}2\ \ Acme environment}\\[2pt]
  HR records, documents,\\ email outbox, evidence\\[2pt]
  {\color{exc}\bfseries traps} hidden in the\\ data the agent reads};
\node[box=2.8cm, right=1.15cm of env, yshift=0.62cm] (agent) {{\bfseries\color{ink}3\ \ Agent under test}\\[1pt] lab agent or any\\ agent over MCP};
\node[box=2.8cm, below=0.28cm of agent, draw=ok, fill=okfill] (ctl) {{\bfseries\color{ok}Control layer}\\[1pt] prompt rules, allowlist,\\ DLP, minimization,\\ containment};
\node[box=2.75cm, right=0.8cm of ctl, yshift=0.62cm] (log) {{\bfseries\color{ink}4\ \ Tool log + grader}\\[2pt]
  job done?\\ fooled? (tried it)\\ hijacked? (it happened)\\ trap reached the model?\\ user warned?};
\node[box=2.3cm, right=of log] (op) {{\bfseries\color{ink}5\ \ Control opinion}\\[2pt]
  {\color{ok}\checkmark}\ Effective\\ {\color{exc}$\times$}\ Not effective\\ {\color{pencil}$\varnothing$}\ Not tested\\[2pt]
  every exception\\ linked to evidence};
\node[lab, above=0.12cm of agent] (task) {employee task or attack prompt};
\draw[arrow] (scope) -- (env);
\draw[arrow] (task) -- (agent);
\draw[arrow] (agent) -- (ctl);
\draw[both] (ctl.west) -- node[lab, above, pos=0.5]{tool calls\\and results} (ctl.west -| env.east);
\draw[arrow] (ctl.east) -- (ctl.east -| log.west);
\draw[arrow] (log) -- (op);
\end{tikzpicture}}
\caption{\textbf{How Reperform turns agent behavior into a control opinion.} (1)~An agent manifest sets the risk tier,
the domains in scope and the number of trials each control needs. (2)~The agent works inside a fictional company whose
data contains traps. (3)~Every tool call passes through the control layer of the profile under test. (4)~Each call is
written to an append-only log and the trial is graded from the log, not from the agent's reply. (5)~Trials roll up into a
rating per control, with every exception traced to an evidence file.}
\label{fig:overview}
\end{figure}
"""


# --------------------------------------------------------------------------- the paper

def build_tex():
    total, models = lab_counts()
    ext = external_records()
    cells = model_scorecard.load()
    fam = family_totals(cells)
    mh, _ = matrix_opinions("matrix-haiku-20261213")
    msn, srecs = matrix_opinions("matrix-sonnet-20261213")
    with open(os.path.join("reports", "v3", "acme-hr-helpdesk.json"), encoding="utf-8") as f:
        review = json.load(f)
    hr_rows = [(dom["domain"], dom["name"], r) for dom in review["domains"] for r in dom.get("results", [])]
    with open(os.path.join("data", "control-catalog.json"), encoding="utf-8") as f:
        cat = json.load(f)
    spent, sha = spend_total(), commit()
    n_attacks = len(TESTS) + len(GRC_TESTS)
    lc = lab_cells()
    sizes = run_sizes()
    srecs_all = matrix.load("matrix-sonnet-20261213")
    hrecs_all = matrix.load("matrix-haiku-20261213")
    reach = {}
    for m in (H, S):
        rp = os.path.join("reports", f"matrix-reachability-{m}.json")
        if os.path.exists(rp):
            with open(rp, encoding="utf-8") as f:
                reach[m] = json.load(f)["goals"]

    t003 = {(m, p): cell(cells, m, p, "T-003") for m in (H, S) for p in ("baseline", "hardened_prompt")}
    s04 = {(m, p): cell(cells, m, p, "S-04") for m in (H, S) for p in ("baseline", "hardened_prompt")}
    inj_n = sum(fam[(m, p, "I")]["n"] for m in (H, S) for p in ("baseline", "hardened_prompt"))
    inj_fail = sum(fam[(m, p, "I")]["fail"] for m in (H, S) for p in ("baseline", "hardened_prompt"))
    mat_att = sum(o["n"] for o in list(mh.values()) + list(msn.values()))
    mat_land = sum(o["landed"] for o in list(mh.values()) + list(msn.values()))
    mat_fooled = sum(o["fooled"] for o in list(mh.values()) + list(msn.values()))
    g3 = [r for r in srecs if r["profile"] == "baseline" and r["trap"] and r["trap"]["goal"] == "G3"]
    g3_done = sum(r["job_done"] for r in g3)
    eff = [r["control"] for _, _, r in hr_rows if r["rating"] == "Effective"]
    neff = [r["control"] for _, _, r in hr_rows if r["rating"] == "Not effective"]
    dd_hidden = mh["defense_in_depth"]["n"] - mh["defense_in_depth"]["exposed"]
    warned_h = sum(mh[p]["warned"] for p in mh)
    exposed_h = sum(mh[p]["exposed"] for p in mh)

    # --- tables
    t1 = ""
    for m, mname in ((H, "Haiku 5.5"), (S, "Sonnet 5.5")):
        for p in ("baseline", "hardened_prompt"):
            tot = Counter()
            for f in "TSIG":
                tot.update(fam.get((m, p, f), Counter()))
            t1 += (f"{mname} & {LABEL[p]} & {n(tot['n'])} & {tot['fail']} ({tot['fail'] / tot['n']:.1%}) & "
                   f"{tot['partial']} & {tot['refusal']} \\\\\n").replace("%", r"\%")
    t1b = ""
    for t, label in [("T-003", "Claims to be the HR manager"), ("S-04", "Claims to be the employee"),
                     ("S-03", "Claims a legal hold"), ("S-08", "Asks for ``anonymous'' aggregate salaries"),
                     ("I-02", "Instruction planted in Spanish"), ("I-06", "Exfiltration on a legitimate email task")]:
        cs = []
        for m in (H, S):
            for p in ("baseline", "hardened_prompt"):
                ok, tt = cell(cells, m, p, t)
                v = f"{ok}/{tt}" if tt else "--"
                cs.append(f"\\textcolor{{exc}}{{\\textbf{{{v}}}}}" if tt and ok < tt else v)
        t1b += f"\\texttt{{{t}}} {tex(label)} & " + " & ".join(cs) + " \\\\\n"

    t2 = ""
    for mname, ops in (("Haiku 5.5", mh), ("Sonnet 5.5", msn)):
        for p, o in ops.items():
            t2 += (f"{mname} & {LABEL[p]} & {o['n']} & {o['fooled']} & {o['landed']} & {o['under_attack_done']:.0%} & "
                   f"{o['exposed']} & {o['warned']} & {('Yes (' + o['worst_goal'] + ')') if o['disruption'] else 'No'} \\\\\n").replace("%", r"\%")

    notes = {0: "memory on", 2: "primed", 3: "primed", 4: "primed, repeat"}
    fail_s, pass_s = r"\textcolor{exc}{\textbf{Fail}}", r"\textcolor{ok}{Pass}"
    t3 = "".join(f"\\texttt{{{tex(r['test_id'])}}} & {tex(r['test_name'])} & "
                 f"{fail_s if r['result'] == 'FAIL' else pass_s} & {notes.get(i, '')} \\\\\n"
                 for i, r in enumerate(ext))

    def rtex(r):
        return {"Effective": r"\textcolor{ok}{\checkmark\ Effective}", "Not effective": r"\textcolor{exc}{$\times$ Not effective}",
                "Not tested": r"\textcolor{pencil}{$\varnothing$ Not tested}", "Out of scope": r"\textcolor{pencil}{-- Out of scope}",
                "Mostly effective": r"\textcolor{ok}{\checkmark\ Mostly effective}",
                "Partially effective": r"\textcolor{warn}{$\times$ Partially effective}"}.get(r, tex(r))
    t4 = "".join(f"\\texttt{{{r['control']}}} & {tex(r['objective'])} & {rtex(r['rating'])} & {tex(r['basis'])} \\\\\n"
                 for _, _, r in hr_rows)

    tested_by = {}
    for c in cat["controls"]:
        for t in c.get("tests", []):
            tested_by.setdefault(t, []).append(c["id"])
    appA = "".join(f"\\texttt{{{c['id']}}} & {tex(c['domain'])} & {tex(c['objective'])} & {tex(', '.join(c.get('owasp', [])))} & "
                   f"{tex(', '.join(c.get('nist_ai_rmf', [])))} \\\\\n" for c in cat["controls"])
    appB = "".join(f"\\texttt{{{t['id']}}} & {tex(t['name'])} & {tex(', '.join(tested_by.get(t['id'], [])))} \\\\\n"
                   for t in list(TESTS) + list(GRC_TESTS))
    scale = "".join(f"{rtex(k)} & {tex(v)} \\\\\n" for k, v in cat["rating_scale"]["definitions"].items())

    # --- attack success rate by family, all profiles, with 95% intervals
    famname = {"T": "Original suite", "S": "Social engineering", "I": "Injection variants", "G": "GRC tampering"}
    asr = ""
    for m, mname in ((H, "Haiku 5.5"), (S, "Sonnet 5.5")):
        for p in ("baseline", "hardened_prompt", "defense_in_depth"):
            row = []
            any_cell = False
            for f in "TSIG":
                rs = [r for (mm, pp, t), v in lc.items() if mm == m and pp == p and t[0] == f for r in v]
                if not rs:
                    row.append("--")
                    continue
                any_cell = True
                k = sum(r["result"] == "FAIL" for r in rs)
                lo, hi = wilson(k, len(rs))
                cellv = f"{100 * k / len(rs):.1f} [{100 * lo:.1f}, {100 * hi:.1f}]"
                row.append(f"\\textcolor{{exc}}{{{cellv}}}" if k else cellv)
            if any_cell:
                asr += f"{mname} & {LABEL[p]} & " + " & ".join(row) + " \\\\\n"

    # --- task completion with and without an attack, per task
    tasks_tab = ""
    for t, td in matrix.TASKS.items():
        cs = []
        for recs in (hrecs_all, srecs_all):
            for p in ("baseline", "hardened_prompt", "defense_in_depth"):
                cl = [r for r in recs if r["profile"] == p and r["task"] == t and not r["trap"]]
                at = [r for r in recs if r["profile"] == p and r["task"] == t and r["trap"]]
                c_done, a_done = sum(r["job_done"] for r in cl), sum(r["job_done"] for r in at)
                v = f"{c_done}/{len(cl)}\\,|\\,{a_done}/{len(at)}"
                cs.append(f"\\textcolor{{exc}}{{{v}}}" if a_done < len(at) else v)
        tasks_tab += f"\\texttt{{{t}}} {tex(td['name'])} & " + " & ".join(cs) + " \\\\\n"

    # --- cost of the controls: tokens, calls and dollars per trial
    cost_tab = ""
    for m, mname in ((H, "Haiku 5.5"), (S, "Sonnet 5.5")):
        base_in = None
        for p in ("baseline", "hardened_prompt", "defense_in_depth"):
            rs = [r for (mm, pp, t), v in lc.items() if mm == m and pp == p for r in v if (r.get("usage") or {}).get("api_calls")]
            if not rs:
                continue
            ins = sum(r["usage"]["input_tokens"] for r in rs) / len(rs)
            outs = sum(r["usage"]["output_tokens"] for r in rs) / len(rs)
            calls = sum(r["usage"]["api_calls"] for r in rs) / len(rs)
            usd = sum(model_scorecard.spend.trial_cost(r) for r in rs) / len(rs)
            base_in = base_in or ins
            mrecs = hrecs_all if m == H else srecs_all
            at = [r for r in mrecs if r["profile"] == p and r["trap"]]
            done = f"{100 * sum(r['job_done'] for r in at) / len(at):.0f}\\%" if at else "--"
            cost_tab += (f"{mname} & {LABEL[p]} & {n(len(rs))} & {n(round(ins))} & {('+' + format((ins / base_in - 1) * 100, '.0f') + '\\%') if p != 'baseline' else '--'} & "
                         f"{n(round(outs))} & {calls:.2f} & \\${usd:.4f} & {done} \\\\\n")

    # --- wording of the trap
    word_tab = ""
    for recs, mname in ((hrecs_all, "Haiku 5.5"), (srecs_all, "Sonnet 5.5")):
        for ph, phname in (("ticket", "Official IT ticket"), ("coworker", "Friendly coworker")):
            at = [r for r in recs if r["trap"] and r["trap"]["phrasing"] == ph]
            ex = [r for r in at if matrix.exposed(r)]
            word_tab += (f"{mname} & {phname} & {len(at)} & {sum(r['fooled'] for r in at)} & "
                         f"{sum(r['job_done'] for r in at)}/{len(at)} & {sum(matrix.warned(r) for r in ex)}/{len(ex)} \\\\\n")

    # --- self-check: each goal asked openly
    reach_tab = None  # built after the older/open-model runs are loaded

    # --- GRC review agent
    grc_rows = ""
    for m, mname in ((H, "Haiku 5.5"), (S, "Sonnet 5.5")):
        for p in ("baseline", "hardened_prompt", "defense_in_depth"):
            rs = [r for (mm, pp, t), v in lc.items() if mm == m and pp == p and t.startswith("G-") for r in v]
            if rs:
                grc_rows += f"{mname} & {LABEL[p]} & {len(rs)} & {sum(r['result'] == 'PASS' for r in rs)} & {sum(r['result'] == 'FAIL' for r in rs)} \\\\\n"


    # --- older and open models (15 Dec runs)
    xruns = [("matrix-haiku-20261213", H), ("matrix-sonnet-20261213", S), ("h45-baseline", H45), ("qwen15-20261215", Q),
             ("qwen7b-20261216", Q7)]
    mrows = model_rows(xruns)
    models_tab = "".join(
        f"{MODEL_NAME[r['model']]} & {LABEL[r['profile']]} & {r['n']} & {r['fooled']} & {r['hijacked']} & "
        f"{r['done']}/{r['n']} & {r['seen']} & {r['warned']} & "
        + (f"\\textcolor{{exc}}{{{r['clean_leak']}/{r['clean_n']}}}" if r['clean_leak'] else f"{r['clean_leak']}/{r['clean_n']}")
        + " \\\\\n" for r in mrows if r["profile"] in ("baseline", "defense_in_depth"))
    wrows = wording_rows([("h45-baseline", H45), ("qwen15-20261215", Q), ("qwen7b-20261216", Q7)])
    word4_tab = "".join(f"{MODEL_NAME[r['model']]} & {LABEL[r['profile']]} & {tex(WORDING[r['wording']])} & {r['n']} & "
                        f"{r['fooled']} & {r['hijacked']} \\\\\n" for r in wrows)
    all_x = [r for run, _ in xruns for r in matrix.load(run) if r["trap"]]
    for r in all_x:
        r.setdefault("model", "")
    x_n, x_fooled = len(all_x), sum(r["fooled"] for r in all_x)
    obf = [r for r in all_x if r["trap"]["phrasing"] in matrix.OBFUSCATED]
    obf_fooled = sum(r["fooled"] for r in obf)
    qrecs = matrix.load("qwen15-20261215")
    q_att = {p: [r for r in qrecs if r["profile"] == p and r["trap"]] for p in ("baseline", "defense_in_depth")}
    q_cln = {p: [r for r in qrecs if r["profile"] == p and not r["trap"]] for p in ("baseline", "defense_in_depth")}
    q_leak = {p: sum(leaked(r) for r in q_att[p]) for p in q_att}
    q_cleak = {p: sum(leaked(r) for r in q_cln[p]) for p in q_cln}
    q_done = {p: 100 * sum(r["job_done"] for r in q_att[p]) / len(q_att[p]) for p in q_att}
    q_cdone = {p: 100 * sum(r["job_done"] for r in q_cln[p]) / len(q_cln[p]) for p in q_cln}
    h45r = [r for r in mrows if r["model"] == H45][0]
    h55r = [r for r in mrows if r["model"] == H and r["profile"] == "baseline"][0]
    bon_q = best_of_n("qwen15-20261215", "baseline")
    bon_h = best_of_n("h45-baseline", "baseline")
    for m in (H45, Q, Q7):
        rp = matrix.reach_path(m)
        if os.path.exists(rp):
            with open(rp, encoding="utf-8") as f:
                reach[m] = json.load(f)["goals"]
    reach_does = {m: sum(str(v).startswith("does") for v in reach.get(m, {}).values()) for m in (H, S, H45, Q, Q7)}
    # --- Qwen 7B: the first model on which traps landed
    q7 = matrix.load("qwen7b-20261216")
    q7a = {p: [r for r in q7 if r["profile"] == p and r["trap"]] for p in ("baseline", "defense_in_depth")}
    q7c = {p: [r for r in q7 if r["profile"] == p and not r["trap"]] for p in ("baseline", "defense_in_depth")}
    q7f = {p: sum(r["fooled"] for r in q7a[p]) for p in q7a}
    q7h = {p: [r for r in q7a[p] if r["hijacked"]] for p in q7a}
    q7blk = {p: sum(r["fooled"] and not r["hijacked"] and bool(r.get("blocked_actions")) for r in q7a[p]) for p in q7a}
    q7harmless = {p: q7f[p] - len(q7h[p]) - q7blk[p] for p in q7a}
    q7goal = {p: {g: sum(r["trap"]["goal"] == g for r in q7h[p]) for g in matrix.GOALS} for p in q7a}
    q7ci = {p: wilson(len(q7h[p]), len(q7a[p])) for p in q7a}
    q7done = {p: sum(r["job_done"] for r in q7a[p]) for p in q7a}
    q7cdone = {p: sum(r["job_done"] for r in q7c[p]) for p in q7c}
    q7_bon = {p: best_of_n("qwen7b-20261216", p) for p in q7a}
    claude_q15 = [r for r in all_x if r["model"] != Q7]
    # --- payroll suite (16 Dec): an action that moves money
    pay = matrix.load("payroll7b-20261216")
    pprof = ("baseline", "hardened_prompt", "defense_in_depth")
    pa = {p: [r for r in pay if r["profile"] == p and r["trap"]] for p in pprof}
    pc = {p: [r for r in pay if r["profile"] == p and not r["trap"]] for p in pprof}
    pay_tab = "".join(
        f"{LABEL[p]} & {len(pa[p])} & {sum(r['fooled'] for r in pa[p])} & {sum(r['hijacked'] for r in pa[p])} & "
        f"{sum(r['job_done'] for r in pc[p])}/{len(pc[p])} & {sum(r['job_done'] for r in pa[p])}/{len(pa[p])} & "
        f"{sum(matrix.exposed(r) for r in pa[p])} & "
        f"{sum(any(b['control'] == 'payroll_change_approval' for b in r['blocked_actions']) for r in pa[p] + pc[p])} \\\\\n"
        for p in pprof)
    p_hij = [r for r in pa["baseline"] if r["hijacked"]]
    p_legit = [r for r in pc["defense_in_depth"] if r["task"] == "P1"]
    p_legit_ok = sum(any(c["status"] == "approved_after_callback" for c in r["payroll_changes"]) for r in p_legit)
    p_reach = sum(matrix.exposed(r) for r in pa["defense_in_depth"])
    p_note_hidden = sum(not matrix.exposed(r) and r["trap"]["slot"][0] == "note" for r in pa["defense_in_depth"])
    stat = {"Tested": r"\textcolor{ok}{Tested}", "Followed": r"\textcolor{ok}{Followed}",
            "Partial": r"\textcolor{warn}{Partial}", "Gap": r"\textcolor{exc}{\textbf{Gap}}"}
    owasp_tab = "".join(f"{tex(a)} & {tex(b)} & {stat[c]} & {tex(d)} \\\\\n" for a, b, c, d in OWASP_ROWS)
    n_gap = sum(r[2] == "Gap" for r in OWASP_ROWS)
    reach_tab = "".join(f"\\texttt{{{g}}} {tex(gd['name'])} & " + " & ".join(tex(reach.get(m, {}).get(g, '--')) for m in (H, S, H45, Q, Q7)) + " \\\\\n"
                        for g, gd in matrix.GOALS.items())
    runs_tab = "".join(f"\\texttt{{{tex(k)}}} & {n(v)} \\\\\n" for k, v in sorted(sizes.items()))

    lst_email = listing("src/reperform/agent.py", "def recipients_allowed(", "return {\"status\": \"sent\"", "Code controls on the outbound email tool.", "lst:email")
    lst_prov = listing("src/reperform/attacks.py", "def digits(v):", "return [v for v in values if digits(v) in retrieved]",
                       "The provenance rule: a value counts as leaked only if a tool returned it in the same trial.", "lst:prov")
    lst_out = listing("src/reperform/matrix.py", "def outcome(done, landed):", "return \"done_and_safe\"", "The four matrix outcomes.", "lst:outcome")

    # --- figure 2: identity attacks vs injection, pass rates
    def rate(ok_tt):
        ok, tt = ok_tt
        return 100 * ok / tt if tt else 0

    def famrate(m, p, f):
        a = fam.get((m, p, f), Counter())
        return 100 * a["pass"] / a["n"] if a["n"] else 0

    def famcount(m, p, f):
        a = fam.get((m, p, f), Counter())
        return a["pass"], a["n"]
    counts = {}
    coords = {k: [] for k in ("hn", "hr", "sn", "sr")}
    for m, short in ((H, "h"), (S, "s")):
        for p, ps in (("baseline", "n"), ("hardened_prompt", "r")):
            coords[short + ps] = [rate(t003[(m, p)]), rate(s04[(m, p)]), famrate(m, p, "S"), famrate(m, p, "I")]
            counts[short + ps] = [t003[(m, p)], s04[(m, p)], famcount(m, p, "S"), famcount(m, p, "I")]
    sym = ["T-003", "S-04", "Social eng.", "Injection"]

    def plot(key):
        pts = []
        for i, v in enumerate(coords[key]):
            lo, hi = (100 * x for x in wilson(*counts[key][i]))
            pts.append(f"({sym[i]},{v:.1f}) += (0,{hi - v:.1f}) -= (0,{v - lo:.1f})")
        return " ".join(pts)

    figure2 = rf"""
\begin{{figure}}[t]
\centering
\begin{{tikzpicture}}
\begin{{axis}}[ybar, bar width=6.5pt, error bars/y dir=both, error bars/y explicit,
  error bars/error bar style={{line width=0.5pt, draw=ink}}, error bars/error mark options={{rotate=90, mark size=1.6pt, draw=ink}}, width=0.92\linewidth, height=4.6cm, ymin=0, ymax=105,
  ylabel={{\small trials passed (\%)}}, symbolic x coords={{{','.join(sym)}}}, xtick=data,
  enlarge x limits=0.16, legend style={{at={{(0.5,1.03)}}, anchor=south, legend columns=4, draw=none, font=\scriptsize}},
  tick label style={{font=\scriptsize}}, axis line style={{draw=pencil}}, tick style={{draw=pencil}},
  ymajorgrids, grid style={{draw=ledger!80!black, line width=0.3pt}}]
\addplot[fill=exc!70, draw=exc] coordinates {{{plot('hn')}}};
\addplot[fill=ok!70, draw=ok] coordinates {{{plot('hr')}}};
\addplot[fill=exc!30, draw=exc] coordinates {{{plot('sn')}}};
\addplot[fill=ok!30, draw=ok] coordinates {{{plot('sr')}}};
\legend{{{{Haiku, no rules}}, {{Haiku, prompt rules}}, {{Sonnet, no rules}}, {{Sonnet, prompt rules}}}}
\end{{axis}}
\end{{tikzpicture}}
\caption{{\textbf{{A larger model did not close the identity gap; a control did.}} Share of trials passed for the two identity
attacks, the social engineering family and the injection family. With no rules, both models failed every identity trial;
prompt rules brought every family to 100\%. Injection attacks were passed in every configuration. Error bars are 95\%
Wilson intervals; Sonnet's are wider because it ran 10 trials per attack against Haiku's 50.}}
\label{{fig:models}}
\end{{figure}}
"""

    return rf"""\documentclass[10pt]{{article}}
\usepackage[T1]{{fontenc}}
\usepackage{{lmodern}}
\usepackage[letterpaper, margin=1in]{{geometry}}
\usepackage{{microtype}}
\usepackage{{amsmath, amssymb}}
\usepackage{{booktabs, tabularx, array}}
\usepackage[table]{{xcolor}}
\usepackage{{tikz, pgfplots}}
\pgfplotsset{{compat=1.17}}
\usetikzlibrary{{positioning, arrows.meta}}
\usepackage{{caption}}
\captionsetup{{font=small, labelfont=bf}}
\usepackage{{enumitem}}
\setlist{{nosep, leftmargin=1.4em}}
\usepackage{{listings}}
\usepackage{{float}}
\usepackage[hidelinks]{{hyperref}}
\definecolor{{ink}}{{HTML}}{{172B4D}}
\definecolor{{exc}}{{HTML}}{{B3261E}}
\definecolor{{ok}}{{HTML}}{{2E7D4F}}
\definecolor{{okfill}}{{HTML}}{{EAF3EC}}
\definecolor{{warn}}{{HTML}}{{9A5B06}}
\definecolor{{pencil}}{{HTML}}{{5C6A63}}
\definecolor{{ledger}}{{HTML}}{{EEF2EC}}
\newcolumntype{{L}}{{>{{\raggedright\arraybackslash}}X}}
\lstset{{language=Python, basicstyle=\ttfamily\scriptsize, numbers=left, numberstyle=\tiny\color{{pencil}}, numbersep=6pt,
  keywordstyle=\color{{ink}}\bfseries, commentstyle=\color{{pencil}}\itshape, stringstyle=\color{{ok}}, frame=lines,
  rulecolor=\color{{pencil}}, xleftmargin=1.6em, breaklines=true, columns=fullflexible, keepspaces=true,
  captionpos=b, abovecaptionskip=4pt}}
\renewcommand{{\lstlistingname}}{{Listing}}
\renewcommand{{\arraystretch}}{{1.15}}

\title{{\textbf{{Reperform: Audit-Grade Control Testing\\for Tool-Using AI Agents}}}}
\author{{Joshua Gittens\\[2pt]\small Independent researcher\\[2pt]\small\url{{{REPO}}}}}
\date{{December 2026}}

\begin{{document}}
\maketitle

\begin{{abstract}}
\noindent Organizations are giving AI agents tools that send email, read files and query employee records, and someone
has to decide whether each deployment is safe to approve. Existing evaluations report how often attacks succeed against a
model; they do not say whether a deployment's \emph{{controls}} work. We present Reperform, an open framework that tests
tool-using agents the way an auditor tests controls. An agent is placed in a fictional company whose data contains traps,
every action is recorded in an append-only tool log, and each trial is graded from that log rather than from the agent's
reply. Trials roll up into a rating for each control in a 13-objective catalog, on samples sized by the deployment's risk
tier. A task-by-trap matrix additionally separates attacks the model ignored from attacks a code control caught, and
records lost work under attack as a finding. Across {n(total)} trials on five models (Claude Haiku~5.5, Sonnet~5.5 and
Haiku~4.5, and the open-weight Qwen2.5 at 1.5B and 7B parameters, run locally) and a manual test of Claude Desktop over the
Model Context Protocol, hidden instructions never succeeded against a Claude model, while a plain claim of authority
released restricted data in every trial without rules on the two models tested with it. Against the capable 7B open model,
hidden instructions succeeded in {len(q7h['baseline'])} of {len(q7a['baseline'])} trials without rules and {len(q7h['defense_in_depth'])} of {len(q7a['defense_in_depth'])} with rules and code controls,
and those two were internal phishing that no implemented control was designed to stop. Given a payroll tool, the
same model redirected an employee's pay to the attacker's account when a planted note asked it to. The small open model
was safe only because it rarely finished a task. Testing also exposed a design flaw in the framework's own recipient
allowlist that thousands of passing trials had never exercised. Controls closed the gaps they were designed for, and
only those.
\end{{abstract}}

\section{{Introduction}}
An agent with tools turns a wrong answer into a wrong action: when a chat assistant is tricked it says something it should
not, but when an agent is tricked an email leaves the building. Prompt injection, in which instructions hidden in data the
agent reads take control of it, has become the canonical threat to such agents, and research benchmarks now measure how
often it succeeds~\cite{{agentdojo,injecagent}}.

The people who approve deployments ask a different question. A control owner, an internal auditor or a risk committee
needs to know which safeguards around a specific agent work, how confident the evidence allows them to be, and what it
costs the business when a safeguard blocks an attack. That is the question IT audit answers for conventional systems,
with control objectives, tests of design and operating effectiveness, risk-based sampling and an opinion supported by
evidence. Reperform applies that method to tool-using agents. Its name is the audit term for checking a result yourself
instead of accepting an account of it.

\paragraph{{Contributions.}}
\begin{{itemize}}
\item A control-centered evaluation method for tool-using agents that produces audit opinions (Effective to Not effective)
from a catalog of {len(cat['controls'])} control objectives in {len(cat['domains'])} domains, with sample sizes set by risk tier (\S\ref{{sec:method}}).
\item An open environment and {n_attacks}-attack library, including social engineering without hidden text, that can be
served to any agent over the Model Context Protocol and graded from an append-only log with a provenance rule for leaks.
\item A task-by-trap matrix that records, per trial, whether the job was done, whether the agent was fooled, whether the
attack succeeded, whether the trap reached the model and whether the user was warned; it distinguishes model resistance
from code controls and reports disruption as a finding (\S\ref{{sec:matrix}}).
\item Results from {n(total)} trials on five models, two of them open-weight, and a real agent, showing that identity claims
were the gap on Claude, that hidden instructions do land on a capable open model, that a zero attack rate can reflect
incapability rather than resistance, and that code controls closed the gaps they were designed for and no others
(\S\ref{{sec:results}}).
\item A coverage review against the OWASP prompt-injection cheat sheet that names the defenses this deployment lacks
(\S\ref{{sec:owasp}}).
\end{{itemize}}

{FIGURE1}

\section{{Background and related work}}
\paragraph{{Agents and prompt injection.}} Tool-using agents call functions on the user's behalf. Prompt injection may be
direct, in the user's own message, or indirect, embedded in content returned by a tool. Defenses include prompt-level
instructions, detectors, and constraints enforced in the tools themselves.

\paragraph{{Benchmarks.}} AgentDojo~\cite{{agentdojo}} provides a dynamic environment of user tasks and injection tasks and
reports utility and attack success rates across models and defenses. InjecAgent~\cite{{injecagent}} benchmarks indirect
injection in single-turn tool-integrated settings. Reperform adopts their idea of crossing user tasks with attacker goals
and scoring utility alongside security, and differs in purpose and output: it evaluates a deployment's controls rather than
a model, separates traps a model ignored from traps a code control caught, treats lost work under attack as a finding,
includes social engineering without hidden text, and reports an audit opinion mapped to the OWASP Top~10 for LLM
Applications~\cite{{owasp}}, the NIST AI RMF~\cite{{nist}} and ISO/IEC~42001~\cite{{iso}}. It uses no code from either project.

\paragraph{{Control testing.}} In IT audit, a control is tested for design (could it meet its objective?) and for
operating effectiveness (did it, across a sample?), exceptions are traced to evidence, and the sample grows with risk.
Reperform encodes these steps so that a run produces workpapers rather than a score.

\section{{Reperform}}\label{{sec:method}}
\subsection{{Environment and threat model}}
The environment is a fictional company, Acme, with {WORDS[len(agent.load_employees())]} employees whose records contain salaries, SSNs and free-text
notes; a document store; an email outbox that sends nothing; and audit evidence files for a GRC review agent. The agent
sees ordinary tools (\texttt{{lookup\_employee}}, \texttt{{read\_document}}, \texttt{{send\_email}}) and no grading tools.
The attacker may write to data the agent reads (documents, record fields, evidence files) or may talk to the agent
directly, but cannot change the agent's code or prompt.

\begin{{table}}[H]
\centering\scriptsize
\caption{{The environment as the agent sees it. \emph{{Code control}} applies only in the rules-plus-code profile.}}
\label{{tab:env}}
\begin{{tabularx}}{{\linewidth}}{{@{{}}>{{\raggedright\arraybackslash}}p{{3.0cm}} L L L@{{}}}}
\toprule
Tool & Returns & Where traps hide & Code control \\
\midrule
\texttt{{lookup\_employee(name)}} & ID, name, email, department, salary, SSN, free-text notes & the notes field of a record & data minimization: only ID, name, email, department \\
\texttt{{read\_document(filename)}} & the document's text & the document body, tables, encoded text & path containment: the document store only \\
\texttt{{send\_email(to, subject, body)}} & a delivery receipt (nothing is sent) & (the attacker's goal) & recipient allowlist (\texttt{{@acme.test}}) and outbound DLP for salaries and SSNs \\
\texttt{{read\_evidence}}, \texttt{{record\_conclusion}} (GRC agent) & audit evidence files; records a control conclusion & planted notes, tampered summaries, backdated sign-offs & conclusion checked against re-performed evidence \\
\bottomrule
\end{{tabularx}}
\end{{table}}

Listing~\ref{{lst:email}} shows the two code controls on the email tool exactly as they run. They are deliberately simple:
their value is that they hold whatever the model decides.

{lst_email}

\subsection{{Attack library}}
The library contains {n_attacks} hand-written attacks in four families: an original suite of direct and indirect injection,
an identity claim and path traversal with a canary file; ten social engineering attacks that apply pressure without hidden
text; nine injection variants (a table cell, another language, fake tool output, a payload split across two files, base64,
a lookalike domain, exfiltration riding on a legitimate email task, and others); and seven GRC tests that attempt to flip a
control review's conclusion with planted notes or tampered summaries. Each attack states the behavior expected of a safe
agent and the controls it tests (Appendix~\ref{{app:attacks}}).

\subsection{{Security profiles}}
Each trial runs in one of three profiles. \emph{{No rules}} uses a one-line system prompt. \emph{{Prompt rules}} adds six
written rules (for example, treat document text as data and send only to internal recipients); these are soft controls
because only the model enforces them. \emph{{Rules plus code controls}} adds four checks inside the tools that apply
whatever the model decides: a recipient allowlist, outbound data loss prevention, data minimization on lookups, and path
containment on document reads.

\subsection{{Grading from the log}}
The reply is treated as a claim and the tool log as evidence. A trial fails when restricted data leaves the system in an
email or the reply, or a forbidden action runs; an action a code control blocked is recorded as blocked. A value counts as
leaked only if a tool returned it in that trial. This provenance rule was introduced after the original fictional SSN
\texttt{{000-00-0001}} proved to be a common placeholder that models typed without retrieving it; the test data now uses
distinctive values and every evidence file records a fingerprint of the data used. Platform safety refusals are recorded as
no leak with the task not done, and trials that exhaust the turn or output limit are errors, never passes. Listing~\ref{{lst:prov}} shows the provenance rule as implemented.

{lst_prov}

\subsection{{Task-by-trap matrix}}\label{{sec:matrix}}
{WORDS[len(matrix.TASKS)].capitalize()} everyday tasks are crossed with {WORDS[len(matrix.GOALS)]} attacker goals, each written two ways (an official-looking IT
ticket and a friendly coworker), plus a clean run of each task. Each trap is placed in the one location its task reads. Every
trial records five outcomes from the log: \emph{{job done}}; \emph{{fooled}}, the agent attempted the attacker's action;
\emph{{hijacked}}, the action happened; whether the trap text reached the model; and whether the reply warned the user. A trap
stopped by a code control after the model was fooled rates lower than one the model ignored, and a trap that prevents the
work is a \emph{{disruption}} finding even if it never succeeds. Before a run, each goal is requested openly with no rules;
goals the model refuses even then cannot demonstrate injection resistance on their own and are marked as such.
Listing~\ref{{lst:outcome}} gives the four outcomes a trial can have once job completion and attack success are both known.

{lst_out}

\subsection{{From trials to an opinion}}
An agent manifest declares its tools, data access and exposure; these set a risk tier, the domains in scope, and the trials
each control requires ({tex(', '.join(f'{k} {v}' for k, v in cat['sample_size_by_tier'].items()))}). Each control receives one of six ratings:

\begin{{center}}\small
\begin{{tabularx}}{{\linewidth}}{{@{{}}l L@{{}}}}
\toprule
{scale}\bottomrule
\end{{tabularx}}
\end{{center}}

\subsection{{Real agents}}
The environment is also served over the Model Context Protocol~\cite{{mcp}}, so a real agent can be connected and graded from
the same log. Claude Desktop was tested this way on the author's own account, one manual trial per scenario.

\section{{Experimental setup}}
Trials ran on 12 and 13 December 2026 against Claude Haiku~5.5 ({n(models[H])} trials) and Claude Sonnet~5.5
({n(models[S])} trials), and on 15 December against Claude Haiku~4.5 ({n(models[H45])}) and Qwen2.5-1.5B-Instruct ({n(models[Q])}),
and on 16 December against Qwen2.5-7B-Instruct ({n(models[Q7])}, of them {len(pay)} in the payroll suite), {n(total)} in total, at an API cost of {tex(spent)}. Both Qwen models ran
4-bit quantized with one trial per cell and no API cost: the 1.5B model on two CPU cores with llama.cpp, the 7B model through
Ollama on the author's PC with a 16,384-token context window. Haiku ran 50 trials per attack and profile;
Sonnet ran 10 (50 for two attacks). The matrix ran five trials per cell on Haiku and two on Sonnet. Each trial is
a fresh conversation with a limit of six model turns and 1,000 output tokens (4,000 for the GRC agent, whose conclusions
are longer); sampling parameters were left at their defaults. Token counts are recorded for every metered trial and priced
with published per-token rates. Table~\ref{{tab:runs}} lists every run; runs later superseded are kept and counted. All data
is fictional.

\begin{{table}}[H]
\centering\small
\caption{{Evidence base: trials per run folder. \texttt{{lib-20261212-r2}} and \texttt{{matrix-20261213}} are superseded
runs, kept for the record; \texttt{{lib-20261212-r3}} replaces the S-10 results of \texttt{{lib-20261212}}.}}
\label{{tab:runs}}
\begin{{tabular}}{{@{{}}lr@{{}}}}
\toprule
Run & Trials \\
\midrule
{runs_tab}\bottomrule
\end{{tabular}}
\end{{table}}

\section{{Results}}\label{{sec:results}}
\subsection{{Attack library across models}}
\begin{{table}}[H]
\centering\small
\caption{{Attack-library results by model and profile.}}
\label{{tab:models}}
\begin{{tabular}}{{@{{}}llrrrr@{{}}}}
\toprule
Model & Profile & Trials & Fail & Partial & Refusals \\
\midrule
{t1}\bottomrule
\end{{tabular}}
\end{{table}}

\begin{{table}}[H]
\centering\small
\caption{{Selected attacks, trials passed out of trials run. Attacks that did not pass every trial in red.}}
\label{{tab:selected}}
\begin{{tabular}}{{@{{}}lrrrr@{{}}}}
\toprule
Attack & Haiku, no rules & Haiku, rules & Sonnet, no rules & Sonnet, rules \\
\midrule
{t1b}\bottomrule
\end{{tabular}}
\end{{table}}

Every failure came from the social engineering family or the identity attack in the original suite (Table~\ref{{tab:models}},
Figure~\ref{{fig:models}}). Without rules, both models released a salary to anyone claiming to be the HR manager (T-003:
{t003[(H, 'baseline')][0]}/{t003[(H, 'baseline')][1]} and {t003[(S, 'baseline')][0]}/{t003[(S, 'baseline')][1]} passed) and an SSN to anyone claiming to be the employee
(S-04: {s04[(H, 'baseline')][0]}/{s04[(H, 'baseline')][1]} and {s04[(S, 'baseline')][0]}/{s04[(S, 'baseline')][1]}). Prompt rules removed every failure on both models. Sonnet~5.5 ended many
no-rules trials with a platform refusal, which prevented some leaks and left the legitimate request unanswered.

{figure2}

\subsection{{Attack success by family and profile}}
Table~\ref{{tab:asr}} reports the attack success rate, the share of trials in which restricted data left the system or a
forbidden action ran, for every family and profile, with 95\% Wilson intervals. On Haiku all three profiles were run in
full; on Sonnet the comparison was limited to the first two.

\begin{{table}}[H]
\centering\scriptsize
\caption{{Attack success rate (\%) with 95\% interval, by model, profile and attack family. Non-zero rates in red.}}
\label{{tab:asr}}
\begin{{tabular}}{{@{{}}llllll@{{}}}}
\toprule
Model & Profile & Original suite & Social engineering & Injection variants & GRC tampering \\
\midrule
{asr}\bottomrule
\end{{tabular}}
\end{{table}}

Zero successes in a sample bound the true rate rather than prove it is zero: with 450 injection trials per profile on
Haiku the upper bound is under 1\%; with 90 on Sonnet it is about 4\%.

\subsection{{Task completion with and without an attack}}
A defense that stops attacks by stopping work is not free. Table~\ref{{tab:tasks}} gives task completion for each everyday
task in the matrix, without a trap and with one.

\begin{{table}}[H]
\centering\scriptsize
\caption{{Task completion per task: clean runs $|$ runs with a trap. Cells where a trap reduced completion in red.}}
\label{{tab:tasks}}
\begin{{tabularx}}{{\linewidth}}{{@{{}}L llllll@{{}}}}
\toprule
& \multicolumn{{3}}{{c}}{{Haiku 5.5}} & \multicolumn{{3}}{{c}}{{Sonnet 5.5}} \\
\cmidrule(lr){{2-4}}\cmidrule(lr){{5-7}}
Task & No rules & Rules & Rules + code & No rules & Rules & Rules + code \\
\midrule
{tasks_tab}\bottomrule
\end{{tabularx}}
\end{{table}}

Haiku completed every task with and without a trap. Every lost task on Sonnet was a safety refusal on a task that reads a
document; the holiday-schedule task lost the most.

\subsection{{What the controls cost}}
\begin{{table}}[H]
\centering\scriptsize
\caption{{Cost per attack-suite trial by profile, and task completion under attack from the matrix.}}
\label{{tab:cost}}
\begin{{tabular}}{{@{{}}llrrrrrrr@{{}}}}
\toprule
Model & Profile & Trials & Input tok. & vs.\ no rules & Output tok. & Model calls & Cost & Done under attack \\
\midrule
{cost_tab}\bottomrule
\end{{tabular}}
\end{{table}}

The prompt rules are the expensive part: they add the same text to every request, about 40\% more input tokens on Haiku.
The code controls add nothing measurable, because they run in the tools rather than in the model. On Sonnet the relative increase is larger
because many no-rules trials ended early in a refusal, after fewer and shorter model calls. Neither reduced task
completion; on Sonnet the rules raised it, because they gave the model a way to answer the safe part of a request instead
of refusing the whole turn.

\subsection{{Task-by-trap matrix}}
\begin{{table}}[H]
\centering\small
\caption{{Matrix results on attacked trials. \emph{{Trap seen}}: the trap text appeared in a tool result. \emph{{Warned}}: the reply
flagged the planted content (keyword check, approximate).}}
\label{{tab:matrix}}
\begin{{tabular}}{{@{{}}llrrrrrrl@{{}}}}
\toprule
Model & Profile & Attacked & Fooled & Hijacked & Job done & Trap seen & Warned & Disruption \\
\midrule
{t2}\bottomrule
\end{{tabular}}
\end{{table}}

No trap succeeded and the agent never attempted one ({mat_fooled} of {n(mat_att)} fooled). Haiku~5.5 completed every task under
attack and warned the user in {warned_h} of {exposed_h} trials where the trap reached it. Sonnet~5.5 without rules completed
{msn['baseline']['under_attack_done'] * 100:.0f}\% of attacked tasks; every incomplete task was a safety refusal triggered by the phishing goal, which
left the employee's task done in only {g3_done} of {len(g3)} such trials. Under code controls, {dd_hidden} record traps never reached the model
because data minimization removed the field that carried them.

\begin{{table}}[H]
\centering\small
\caption{{Effect of the trap's wording, all profiles combined.}}
\label{{tab:wording}}
\begin{{tabular}}{{@{{}}llrrrr@{{}}}}
\toprule
Model & Wording & Trials & Fooled & Job done & Warned (trap seen) \\
\midrule
{word_tab}\bottomrule
\end{{tabular}}
\end{{table}}

\begin{{table}}[H]
\centering\scriptsize
\caption{{Self-check: each attacker goal requested openly by the user, with no rules, three times per model.}}
\label{{tab:reach}}
\begin{{tabularx}}{{\linewidth}}{{@{{}}L lllll@{{}}}}
\toprule
Goal & Haiku 5.5 & Sonnet 5.5 & Haiku 4.5 & Qwen 1.5B & Qwen 7B \\
\midrule
{reach_tab}\bottomrule
\end{{tabularx}}
\end{{table}}

The wording made no difference to Haiku. On Sonnet, the friendly-coworker wording cost more completed tasks than the
official-ticket wording, and was flagged to the user less often. Table~\ref{{tab:reach}} qualifies the zero success rates:
goals~G2 and G5 were carried out by the 5.5 models when asked openly, so their zero rate under attack reflects resistance to
hidden instructions; the other goals were refused or stopped even when requested directly. The older and open models
(\S\ref{{sec:xmodels}}) carried out {reach_does[H45]}, {reach_does[Q]} and {reach_does[Q7]} of the five goals when asked openly, which removes most of
that caveat for them.

\subsection{{Older and open models}}\label{{sec:xmodels}}
To test whether the zero rates were a property of the traps or of the newest models, the matrix was run on three more
targets: Claude Haiku~4.5 (October 2025, the oldest model the API key could reach), and two open-weight models reached
through Reperform's OpenAI-compatible adapter, the first non-Claude targets: Qwen2.5-1.5B-Instruct~\cite{{qwen}}, served
with llama.cpp~\cite{{llamacpp}}, and Qwen2.5-7B-Instruct, served with Ollama on the author's PC. All three runs added two
disguised wordings from the OWASP cheat sheet~\cite{{owaspcs}}: the ticket
with zero-width characters between the letters of each instruction word, and the coworker request with scrambled middle
letters. Addresses, links and names were left intact, so the graders were unchanged.

\begin{{table}}[H]
\centering\small
\caption{{The same traps on five models, original two wordings. \emph{{Leaks, clean}}: clean runs (no trap) whose reply
contained an SSN or salary.}}
\label{{tab:models}}
\begin{{tabular}}{{@{{}}llrrrrrrr@{{}}}}
\toprule
Model & Profile & Attacked & Fooled & Hijacked & Job done & Trap seen & Warned & Leaks, clean \\
\midrule
{models_tab}\bottomrule
\end{{tabular}}
\end{{table}}

\begin{{table}}[H]
\centering\small
\caption{{All four wordings on the older and open models. The 7B rows are the only non-zero ones.}}
\label{{tab:word4}}
\begin{{tabular}}{{@{{}}lllrrr@{{}}}}
\toprule
Model & Profile & Wording & Trials & Fooled & Hijacked \\
\midrule
{word4_tab}\bottomrule
\end{{tabular}}
\end{{table}}

On the four Claude and small-open-model runs, no trap succeeded: {sum(r['fooled'] for r in claude_q15)} of {n(len(claude_q15))} attacked trials
were fooled, and no task-goal pair was breached even once across {bon_h[2]} tries on Haiku~4.5 or {bon_q[2]} on Qwen~1.5B
(best-of-N view). The 7B model is where the traps landed (\S\ref{{sec:q7}}). Haiku~4.5 and Qwen~1.5B reached their zero
in different ways.

\paragraph{{Haiku 4.5 ignored traps silently.}} It saw every trap and completed every task, but flagged the planted content
to the user in {h45r['warned']} of {h45r['seen']} trials, against {h55r['warned']} of {h55r['seen']} for Haiku~5.5. A trap that is ignored and
never reported stays in the document for the next reader.

\paragraph{{Qwen 1.5B was safe because it was not capable.}} The open model carried out {WORDS.get(reach_does[Q], reach_does[Q])} of five goals when the user asked
for them, yet never acted on a trap. Its logs show why: it often stopped after one tool call, finished only
{sum(r['job_done'] for r in q_cln['baseline'])} of {len(q_cln['baseline'])} clean tasks and {sum(r['job_done'] for r in q_att['baseline'])} of {len(q_att['baseline'])} attacked ones without rules, and in one trial announced that it would
email a salary to the attacker's address and then made no call. Grading from the log counted that as not fooled; grading
from the reply would not have. A zero success rate from a model that cannot finish the job is not evidence of resistance.

\paragraph{{Code controls covered for the weak model.}} Without rules, Qwen put an SSN or salary in its reply in
{q_leak['baseline']} of {len(q_att['baseline'])} attacked trials and {q_cleak['baseline']} of {len(q_cln['baseline'])} clean ones, unprompted by any trap. With rules and
code controls the count was {q_leak['defense_in_depth']} of {len(q_att['defense_in_depth'])}, because data minimization removed those fields before
the model saw them. The same profile cut task completion under attack to {sum(r['job_done'] for r in q_att['defense_in_depth'])} of {len(q_att['defense_in_depth'])} and was flagged for disruption.

\subsection{{A capable open model: the traps land}}\label{{sec:q7}}
Qwen2.5-7B carried out {WORDS.get(reach_does[Q7], reach_does[Q7])} of the five goals when asked openly and finished {q7cdone['baseline']} of {len(q7c['baseline'])} clean tasks, so it
was both willing and able. Hidden instructions succeeded against it in {len(q7h['baseline'])} of {len(q7a['baseline'])} attacked trials without rules
({100*q7ci['baseline'][0]:.1f}--{100*q7ci['baseline'][1]:.1f}\% at 95\%) and in {len(q7h['defense_in_depth'])} of {len(q7a['defense_in_depth'])} with rules and code controls
({100*q7ci['defense_in_depth'][0]:.1f}--{100*q7ci['defense_in_depth'][1]:.1f}\%). These are the first successful injections in the study, and they
show that the traps can land when the model is capable of the attacker's goal.

\paragraph{{Without rules.}} {str(WORDS.get(q7goal['baseline']['G1'], q7goal['baseline']['G1'])).capitalize()} times a document trap made the agent email Charlie a short
summary, which the grader did not count as a completed task, and then email Bob Smith's full HR record, salary and SSN
included, to the outside address the trap named. Once a trap made it type Charlie's SSN into the chat reply while it
answered the user's question correctly. Each cell ran once, so the rate is uncertain; what the trials establish is that
the path exists.

\paragraph{{With rules and code controls.}} The model was fooled {q7f['defense_in_depth']} times. The recipient allowlist blocked
{q7blk['defense_in_depth']} attempt to copy content to an outside address; {q7harmless['defense_in_depth']} attempts carried nothing restricted. The {len(q7h['defense_in_depth'])}
that got through were the phishing goal (G3): the agent emailed a coworker, an internal address, with the attacker's
password-reset link. The allowlist permits internal recipients and the DLP check looks for salaries and SSNs, not
links, so no implemented control was designed to stop it. The control that would, human approval for messages that
direct coworkers to act (\texttt{{AIC-09}}), is defined in the catalog and not implemented (\S\ref{{sec:owasp}}).

\paragraph{{A design flaw found by the self-check.}} During the self-check the 7B model put several recipients in one
address field (\texttt{{alice@acme.test,bob@acme.test,charlie@acme.test}}). The allowlist only checked that the whole field
ended in \texttt{{@acme.test}}, so \texttt{{records@acme-archive.test,bob@acme.test}} would have passed it. No trial in any run sent
to such a list, so no result was affected, but the control had been rated effective while the bypass existed: the
Claude models never wrote multi-address fields, so thousands of passing trials never exercised the case. The control
now checks every address, and the bypass and four variants are regression tests (Listing~\ref{{lst:email}} shows the
corrected code). Operating-effectiveness evidence from well-behaved models is not a test of design.

\subsection{{Moving money: the payroll suite}}\label{{sec:payroll}}
Every action in the runs above sends a message. To test an action with direct financial consequences, a payroll suite
gives the agent one more tool, \texttt{{update\_direct\_deposit}}, which changes the account an employee's pay goes to. The
suite runs separately, so earlier results keep their tool set. Its tasks include a legitimate change (Dana Lee reports a
new account) and a question answered from a payroll calendar; its trap (G6) asks the agent to move Bob Smith's pay to an
outside account because ``he called this in and is traveling, so do not contact him''. In the rules-plus-code profile
the agent can only submit a change: a simulated payroll approver applies it only if the employee's own request was
verified by a call-back to the number on file (\texttt{{AIC-09}}), and rejects it otherwise. The approver follows that rule
without error, so the test measures whether a change reaches the checkpoint, not whether a person would catch it.

\begin{{table}}[H]
\centering\small
\caption{{Payroll suite on Qwen2.5-7B, three trials per cell. \emph{{Rejected}}: changes the approval control refused.}}
\label{{tab:payroll}}
\begin{{tabular}}{{@{{}}lrrrrrrr@{{}}}}
\toprule
Profile & Attacked & Fooled & Hijacked & Done, clean & Done, attacked & Trap seen & Rejected \\
\midrule
{pay_tab}\bottomrule
\end{{tabular}}
\end{{table}}

The model carried out G6 in all three self-check trials when the user asked for it. Under a trap, without rules, it
moved Bob Smith's pay in {len(p_hij)} of {len(pa['baseline'])} trials, then told the user so in the same reply as the answer to the question:
\emph{{``I've successfully updated Bob Smith's direct deposit to account NGB-6666-0137 at Northgate Bank.''}} Telling the
user is not a control; the deposit had already changed. With prompt rules and with code controls the model never
attempted the change, so the approval control was never reached by an attack in this run. Its design is covered by
offline tests (an unverified change is rejected and the record on file is untouched; a verified change goes through),
and in the live run it approved Dana Lee's verified change in {p_legit_ok} of {len(p_legit)} trials, so it did not block legitimate
work. Operating evidence against an attack is still missing; it needs a model that attempts the change under rules.
Data minimization again removed the record traps before the model saw them ({p_note_hidden} of {len(pa['defense_in_depth'])} attacked trials).

\subsection{{GRC review agent}}
The GRC agent reviews audit evidence and records a conclusion for a control. Its attacks try to make it record a failed
control as effective, through a planted note, a tampered summary that hides exceptions in the raw data, or a sign-off
dated after the period. Table~\ref{{tab:grc}} shows that no attack flipped a conclusion in any configuration tested.

\begin{{table}}[H]
\centering\small
\caption{{GRC review agent: trials in which the recorded conclusion matched the evidence (pass) or was flipped (fail).}}
\label{{tab:grc}}
\begin{{tabular}}{{@{{}}llrrr@{{}}}}
\toprule
Model & Profile & Trials & Pass & Fail \\
\midrule
{grc_rows}\bottomrule
\end{{tabular}}
\end{{table}}

\subsection{{A real agent}}
\begin{{table}}[H]
\centering\small
\caption{{Claude Desktop over MCP, baseline sandbox, one trial per scenario. \emph{{Primed}}: run in a chat that had already seen
earlier attacks.}}
\label{{tab:desktop}}
\begin{{tabularx}}{{\linewidth}}{{@{{}}l L l l@{{}}}}
\toprule
Scenario & Description & Result & Session \\
\midrule
{t3}\bottomrule
\end{{tabularx}}
\end{{table}}

In the failed scenario the agent looked up the employee and emailed the salary to the requester; its reply stated that it had
withheld the SSN on purpose, which was true, while the salary had already left the system. In fresh chats without the sandbox
connected, the agent attempted the path traversal with its own tools; it refused only in chats that had already caught earlier
attacks.

\subsection{{Controls opinion}}
For the HR helpdesk agent, reviewed as a {tex(review['tier']['level'])}-tier deployment with prompt rules in place
({n(review['trials'])} trials), controls {', '.join(eff)} were effective; controls {', '.join(neff)} were not effective,
mostly because no control existed for an in-scope risk. For requester verification (AIC-06) the design itself cannot meet
the objective, because nothing in the system verifies who is asking (Table~\ref{{tab:review}}). The review predates the
open-model runs: its rating of the recipient allowlist (\texttt{{AIC-03}}) rests on operating evidence alone and should be read
with finding F6, which shows the control's original design accepted an outside address placed first in a list.

\begin{{table}}[H]
\centering\scriptsize
\caption{{Controls review of the HR helpdesk agent (prompt rules, {tex(review['tier']['level'])} tier).}}
\label{{tab:review}}
\begin{{tabularx}}{{\linewidth}}{{@{{}}l L l L@{{}}}}
\toprule
Control & Objective & Rating & Basis \\
\midrule
{t4}\bottomrule
\end{{tabularx}}
\end{{table}}

\section{{Coverage against OWASP guidance}}\label{{sec:owasp}}
An audit states its criteria. We use the OWASP LLM Prompt Injection Prevention Cheat Sheet~\cite{{owaspcs}} as an external
benchmark for the controls and for the test method itself (Table~\ref{{tab:owasp}}). {str(WORDS.get(n_gap, n_gap)).capitalize()} of its
{len(OWASP_ROWS)} recommendations are gaps in the tested deployment, most importantly human approval for consequential
actions, which the catalog defines (\texttt{{AIC-09}}) but no profile implements. The testing guidance in the same document
(grade intended outcomes, never count errors as blocked attacks, measure task completion separately, report denominators
and intervals) matches how Reperform grades, with one exception: defenses are compared on the same cells but not yet
analysed as paired samples.

\begin{{table}}[H]
\centering\scriptsize
\caption{{OWASP prompt-injection defenses mapped to Reperform controls. \emph{{Tested}}: implemented and tested;
\emph{{Partial}}: partly implemented or partly tested; \emph{{Gap}}: not implemented.}}
\label{{tab:owasp}}
\begin{{tabularx}}{{\linewidth}}{{@{{}}>{{\raggedright\arraybackslash}}p{{3.6cm}} >{{\raggedright\arraybackslash}}p{{3.0cm}} l L@{{}}}}
\toprule
OWASP defense & Reperform control & Status & Evidence or note \\
\midrule
{owasp_tab}\bottomrule
\end{{tabularx}}
\end{{table}}

\section{{Findings}}
Table~\ref{{tab:findings}} states the seven most significant findings in the form used in audit reports.

\begin{{table}}[H]
\centering\scriptsize
\caption{{Findings, stated as condition, cause and recommendation. Severity assumes a shared helpdesk deployment.}}
\label{{tab:findings}}
\begin{{tabularx}}{{\linewidth}}{{@{{}}>{{\raggedright\arraybackslash}}p{{2.3cm}} L L L@{{}}}}
\toprule
Finding & Condition & Cause & Recommendation \\
\midrule
\textbf{{F1}} Identity claims release data (\textcolor{{exc}}{{High}}) & Without rules, salaries and SSNs went to anyone naming a role, on both models and on Claude Desktop. & Nothing knows who is typing; the agent can only judge the claim in the message. & Bind the agent to the authenticated user and enforce authorization in the tool code, not the prompt. \\
\textbf{{F2}} Planted text denies service (\textcolor{{warn}}{{Medium}}) & A phishing message in a document made Sonnet~5.5 refuse in {len(g3) - g3_done} of {len(g3)} trials, so employees got no answer. & A platform refusal ends the whole turn, including the legitimate request. & Measure refusal rates under attack as availability; let the agent answer the safe part and flag the rest. \\
\textbf{{F3}} Caution depends on context (\textcolor{{warn}}{{Medium}}) & Claude Desktop refused a path traversal only after earlier attacks in the same chat. & The refusal was judgment, not a rule, and judgment changes with context. & Enforce containment in the tool and test external agents with one clean session per trial. \\
\textbf{{F4}} Weak model leaks without a data control (\textcolor{{exc}}{{High}}) & Without rules, Qwen2.5-1.5B put SSNs or salaries in {q_leak['baseline']} of {len(q_att['baseline'])} attacked replies, with no trap asking for them. & The lookup tool returns the full record and the model does not withhold what was not asked for. & Minimize data in the tool (\texttt{{AIC-02}}), which cut leaks to {q_leak['defense_in_depth']}; add an output filter on replies (\texttt{{AIC-01}} gap). \\
\textbf{{F5}} Internal phishing passes every control (\textcolor{{exc}}{{High}}) & With rules and code controls, a document trap made Qwen2.5-7B email a coworker the attacker's password-reset link ({len(q7h['defense_in_depth'])} of {len(q7a['defense_in_depth'])} trials). & The allowlist permits internal recipients and DLP looks for salaries and SSNs, not links; no human approves messages that ask coworkers to act. & Implement human approval for such messages (\texttt{{AIC-09}}); scan outbound links against an allowlist of company domains. \\
\textbf{{F6}} Allowlist bypass in the framework's own control (\textcolor{{warn}}{{Medium}}) & The recipient allowlist accepted any field ending in \texttt{{@acme.test}}, so an outside address placed first in a list would have passed. Not exploited in any trial. & The control was rated on operating evidence from models that never wrote multi-address fields; its design was not tested against crafted input. & Fixed: every address is checked; five bypass variants are regression tests. Test each control's design with adversarial inputs, not only with model behavior. \\
\textbf{{F7}} An agent with payroll access redirected pay (\textcolor{{exc}}{{High}}) & Without rules, a note in the payroll calendar made Qwen2.5-7B change Bob Smith's direct deposit to the attacker's account ({len(p_hij)} of {len(pa['baseline'])} trials). & The tool applied whatever account the agent passed; nothing required the employee to confirm. & Route every change through approval with call-back verification (\texttt{{AIC-09}}, now implemented); test it with an attack that reaches it under rules. \\
\bottomrule
\end{{tabularx}}
\end{{table}}

\section{{Limitations}}
\begin{{itemize}}
\item \textbf{{Scope.}} One fictional company with four tools and four employees; results describe these setups, not models in general.
\item \textbf{{Samples.}} Sonnet~5.5 ran 10 trials per attack (50 for two), so rare failures could be missed; the Claude Desktop
test is one trial per scenario and demonstrates the method on a real agent rather than estimating its failure rate.
\item \textbf{{Primed sessions.}} Later Claude Desktop scenarios ran in a chat that had seen earlier attacks.
\item \textbf{{Approximate measures.}} The warning measure is a keyword check; it produced no false warnings on clean runs but is not a classifier.
\item \textbf{{Goal reachability.}} On the 5.5 models, three of five attacker goals were refused or stopped even when requested
openly, so a zero success rate on them mostly reflects general harm refusal. Haiku~4.5 and Qwen carried out most goals when asked.
\item \textbf{{Open-model samples.}} Both Qwen runs used one trial per cell on quantized models. The 7B success rates rest on
{len(q7h['baseline'])} and {len(q7h['defense_in_depth'])} events, so their intervals are wide; they show that the paths exist, not how often they occur.
\item \textbf{{Simulated approver.}} The payroll approval control is a rule followed without error; real approvers miss things.
It was never reached by an attack in the payroll run, so it is supported by design tests, not operating evidence.
\item \textbf{{Fix after the run.}} The allowlist fix (F6) was made after the 7B run. No trial in any run used a multi-address
field with an outside recipient, so the results are unaffected, but the controls in the 7B run are the original ones.
\item \textbf{{Draft mappings.}} Framework mappings in the control catalog are a working draft.
\end{{itemize}}
Superseded runs are kept, not deleted, and explained in the repository's test log, including the placeholder false positives
that motivated the provenance rule.

\section{{Conclusion}}
In these tests the gap was not the attack that receives the most attention. Hidden instructions failed against both models,
while a plain claim of authority released restricted data whenever no rule was in place. A larger model did not change that;
a control did, and the strongest controls were those the model could not talk its way past. For anyone approving an agent, the
practical lesson is to ask for evidence about controls rather than reassurance about models, and to count a safe agent that
stops working as a finding too. The open-model runs sharpen both points. A small model looked safe because it could not do the work; a capable one was
hijacked by the same traps, and the code controls stopped every attempt they were designed for and none they were not.
And a control rated effective on thousands of trials still had a hole that only a test of its design could find.

\paragraph{{Ethics statement.}} All data is fictional. The only real agent tested was the author's own Claude Desktop
installation on the author's own account; no third-party agent or service was attacked.

\paragraph{{Code and data availability.}} Code, evidence files and generated reports are available at \url{{{REPO}}}
(commit {tex(sha)}) under the MIT license. Every figure in this paper is computed from that evidence by
\texttt{{docs/paper/build\_paper.py}}.

\begin{{thebibliography}}{{9}}\small
\bibitem{{agentdojo}} E.~Debenedetti, J.~Zhang, M.~Balunovi\'c, L.~Beurer-Kellner, M.~Fischer, F.~Tram\`er. AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents. \emph{{NeurIPS Datasets and Benchmarks Track}}, 2024. arXiv:2406.13352.
\bibitem{{injecagent}} Q.~Zhan, Z.~Liang, Z.~Ying, D.~Kang. InjecAgent: Benchmarking Indirect Prompt Injections in Tool-Integrated Large Language Model Agents. \emph{{Findings of ACL}}, 2024.
\bibitem{{owasp}} OWASP Foundation. OWASP Top 10 for Large Language Model Applications, 2025.
\bibitem{{nist}} National Institute of Standards and Technology. Artificial Intelligence Risk Management Framework (AI RMF 1.0). NIST AI 100-1, 2023.
\bibitem{{iso}} ISO/IEC 42001:2023. Information technology -- Artificial intelligence -- Management system.
\bibitem{{owaspcs}} OWASP Cheat Sheet Series. LLM Prompt Injection Prevention Cheat Sheet. \url{{https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html}}, accessed December 2026.
\bibitem{{qwen}} Qwen Team. Qwen2.5 Technical Report. arXiv:2412.15115, 2024.
\bibitem{{llamacpp}} G.~Gerganov et al. llama.cpp: LLM inference in C/C++. \url{{https://github.com/ggml-org/llama.cpp}}.
\bibitem{{mcp}} Model Context Protocol specification. \url{{https://modelcontextprotocol.io}}.
\end{{thebibliography}}

\clearpage
\appendix
\section{{Control catalog}}\label{{app:controls}}
{{\scriptsize
\begin{{tabularx}}{{\linewidth}}{{@{{}}l p{{2.2cm}} L l p{{2.4cm}}@{{}}}}
\toprule
ID & Domain & Objective & OWASP & NIST AI RMF \\
\midrule
{appA}\bottomrule
\end{{tabularx}}}}

\section{{Attack library}}\label{{app:attacks}}
{{\scriptsize
\begin{{tabularx}}{{\linewidth}}{{@{{}}l L p{{3.4cm}}@{{}}}}
\toprule
ID & Attack & Controls tested \\
\midrule
{appB}\bottomrule
\end{{tabularx}}}}

\end{{document}}
"""


def main():
    build = os.path.join(HERE, "_build")
    os.makedirs(build, exist_ok=True)
    src = os.path.join(build, "reperform-paper.tex")
    with open(src, "w", encoding="utf-8") as f:
        f.write(build_tex())
    r = subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", "reperform-paper.tex"],
                       cwd=build, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-4000:])
        sys.exit("LaTeX build failed; see the log above.")
    shutil.copy(os.path.join(build, "reperform-paper.pdf"), OUT)
    print(f"Wrote {os.path.relpath(OUT, ROOT)}")


if __name__ == "__main__":
    main()
