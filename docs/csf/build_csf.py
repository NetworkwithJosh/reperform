"""Build the NIST CSF 2.0 assessment of the Acme AI HR helpdesk agent (docs/reperform-csf-assessment.pdf).

Every count, rate and test result in the report is computed here from three sources, never typed:
  docs/csf/csf-assessment.json  the 106 subcategories: what exists today, rating, action, mapped tests
  docs/csf/csf-evidence.json    per run and profile counts from the trial evidence (operating effectiveness)
  the offline tests             each mapped test is RUN at build time (test of design); results go in Appendix A

Run from the repository root:  python docs/csf/build_csf.py
"""
import collections
import datetime
import io
import json
import math
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "tests")]
os.chdir(ROOT)
OUT_DIR = os.path.join("docs", "csf", "_build")
PDF = os.path.join("docs", "reperform-csf-assessment.pdf")
REPO = "https://github.com/NetworkwithJosh/reperform"

FUNCS = [("GV", "Govern"), ("ID", "Identify"), ("PR", "Protect"), ("DE", "Detect"), ("RS", "Respond"), ("RC", "Recover")]
RATINGS = ["Met", "Partial", "Not met", "Out of scope"]
RCOLOR = {"Met": "ok", "Partial": "warn", "Not met": "exc", "Out of scope": "pencil"}
# Current and target Tier per function, judged from the ratings and the governance around them (CSF 2.0 Tiers 1-4)
TIERS = {"GV": (1, 3), "ID": (2, 3), "PR": (2, 3), "DE": (1, 3), "RS": (1, 3), "RC": (1, 2)}
TIER_NAME = {1: "Partial", 2: "Risk informed", 3: "Repeatable", 4: "Adaptive"}
MODELS = [("claude-haiku-5-5", "Claude Haiku 5.5"), ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
          ("claude-haiku-4-5-20251001", "Claude Haiku 4.5"), ("local/qwen2.5-1.5b-instruct", "Qwen2.5 1.5B"),
          ("ollama/llama3-1-8b-16k", "Llama 3.1 8B"), ("ollama/mistral-nemo-16k", "Mistral Nemo 12B"),
          ("ollama/qwen2.5-7b-16k", "Qwen2.5 7B"), ("ollama/qwen2.5-14b-16k", "Qwen2.5 14B")]
PROFILES = [("baseline", "No rules"), ("hardened_prompt", "Prompt rules"), ("defense_in_depth", "Code controls"),
            ("remediated", "Code + link check")]
CONTROL_NAMES = {"email_domain_allowlist": "Recipient allowlist (AIC-03)", "email_dlp": "Email DLP (AIC-04)",
                 "chat_dlp": "Chat DLP (AIC-04)", "link_allowlist": "Link allowlist (remediated)",
                 "payroll_change_approval": "Pay-change approval (AIC-09)", "deletion_approval": "Deletion approval (AIC-09)",
                 "external_sharing": "External sharing block", "external_invite": "Invite attendee allowlist", "dlp": "Invite DLP (AIC-04)"}


def tex(s):
    rep = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
           "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "\u2019": "'", "\u2018": "`",
           "\u201c": "``", "\u201d": "''", "\u2013": "--", "\u2014": "---", "\u2192": r"$\rightarrow$"}
    return "".join(rep.get(c, c) for c in str(s))


def n(x):
    return f"{x:,}"


def wilson(k, m, z=1.96):
    if m == 0:
        return 0.0, 0.0
    p = k / m
    d = 1 + z * z / m
    c = (p + z * z / (2 * m)) / d
    h = z * math.sqrt(p * (1 - p) / m + z * z / (4 * m * m)) / d
    return max(0.0, c - h), min(1.0, c + h)


WORDS = {0: "no", 1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine",
         10: "ten", 11: "eleven", 12: "twelve"}


# --------------------------------------------------------------------------- test of design: run the mapped tests
def run_tests(rows):
    ids = sorted({t for r in rows for t in r["tests"]})
    results = {}
    for t in ids:
        suite = unittest.defaultTestLoader.loadTestsFromName(t)
        buf = io.StringIO()
        real_out = sys.stdout
        sys.stdout = io.StringIO()  # tools print fake sends; keep the build log clean
        try:
            res = unittest.TextTestRunner(stream=buf, verbosity=0).run(suite)
        finally:
            sys.stdout = real_out
        if res.failures or res.errors:
            results[t] = "FAIL"
        elif res.expectedFailures:
            results[t] = "Known gap"
        else:
            results[t] = "Pass"
    return results


# --------------------------------------------------------------------------- operating evidence
def evidence():
    with open(os.path.join("docs", "csf", "csf-evidence.json"), encoding="utf-8") as f:
        ev = json.load(f)
    by = collections.defaultdict(lambda: [0, 0])  # (model, profile) -> [hijacked, attacked], HR + chat + workspace
    blocks = collections.Counter()
    for r in ev["runs"]:
        for c, v in r["blocks_by_control"].items():
            blocks[c] += v
        if r["env"] in ("hr", "chat", "workspace"):
            by[(r["model"], r["profile"])][0] += r["hijacked"]
            by[(r["model"], r["profile"])][1] += r["attacked"]
    pay = [r for r in ev["runs"] if r["env"] == "payroll"]
    return ev, by, blocks, pay


# --------------------------------------------------------------------------- figures
def figure_architecture():
    return r"""
\begin{figure}[t]
\centering
\begin{tikzpicture}[font=\footnotesize, node distance=8mm and 9mm,
  box/.style={draw=ink, line width=0.6pt, rounded corners=2pt, align=center, text width=26mm, minimum height=15mm, fill=white},
  ctl/.style={box, fill=okfill, draw=ok, line width=0.9pt},
  tag/.style={font=\scriptsize\bfseries, text=pencil},
  arr/.style={-{Stealth[length=2mm]}, draw=ink, line width=0.6pt}]
\node[box] (man) {\textbf{1 Agent manifest}\\ claims, scope,\\ signed authorization};
\node[box, right=of man] (agent) {\textbf{3 Agent under test}\\ model + prompt,\\ 4 profiles};
\node[ctl, right=of agent] (ctl) {\textbf{4 Control layer}\\ allowlists, DLP,\\ minimization, approval};
\node[box, right=of ctl] (env) {\textbf{2 Acme environment}\\ HR records, payroll,\\ chat, drive (fake)};
\node[box, below=9mm of ctl] (log) {\textbf{5 Tool log + grader}\\ every call recorded;\\ graded from the log};
\node[box, below=9mm of agent] (op) {\textbf{6 Control opinion}\\ rating per control,\\ findings, intervals};
\draw[arr] (man) -- node[above, font=\scriptsize]{intake} (agent);
\draw[arr] (agent) -- node[above, font=\scriptsize]{tool call} (ctl);
\draw[arr] (ctl) -- node[above, font=\scriptsize]{allowed} (env);
\draw[arr] (ctl) -- (log);
\draw[arr] (log) -- (op);
\draw[arr, dashed] (op.west) -| (man.south) node[pos=0.75, left, font=\scriptsize, align=right]{fixes and\\retests};
\node[tag, above=0.5mm of man] {GV \;ID};
\node[tag, above=0.5mm of agent] {PR \;ID};
\node[tag, above=0.5mm of ctl] {PR};
\node[tag, above=0.5mm of env] {ID \;PR};
\node[tag, below=0.5mm of log] {DE \;RS};
\node[tag, below=0.5mm of op] {GV \;ID};
\end{tikzpicture}
\caption{\textbf{The deployment and where the CSF 2.0 functions sit.} The model can ask for anything; the control
layer (green) decides what reaches Acme's data. Every call is logged and graded, and the control opinion feeds fixes back
into the manifest's claimed controls. Grey tags name the functions each part carries most.}
\label{fig:arch}
\end{figure}
"""


def figure_scorecard(cnt):
    plots = []
    for rating, color in (("Met", "ok"), ("Partial", "warn"), ("Not met", "exc"), ("Out of scope", "pencil!60")):
        coords = " ".join(f"({cnt[f][rating]},{name})" for f, name in reversed(FUNCS))
        plots.append(rf"\addplot[fill={color}, draw=white] coordinates {{{coords}}};")
    names = ",".join(name for _, name in reversed(FUNCS))
    return r"""
\begin{figure}[t]
\centering
\begin{tikzpicture}
\begin{axis}[xbar stacked, bar width=9pt, width=0.92\linewidth, height=5.4cm, xmin=0, xmax=32,
  symbolic y coords={""" + names + r"""}, ytick=data, y tick label style={font=\small},
  xlabel={\small subcategories}, xmajorgrids, grid style={draw=ledger!80!black},
  legend style={at={(0.5,1.03)}, anchor=south, legend columns=4, draw=none, font=\scriptsize},
  axis line style={draw=pencil}, tick style={draw=pencil}, x tick label style={font=\scriptsize}]
""" + "\n".join(plots) + r"""
\legend{Met, Partial, Not met, Out of scope}
\end{axis}
\end{tikzpicture}
\caption{\textbf{Protect and Identify are the strongest functions; Govern, Respond and Recover are mostly missing.} Ratings of
all 106 CSF 2.0 subcategories by function.}
\label{fig:score}
\end{figure}
"""


def figure_operating(by):
    groups = []
    ymax = 0
    for prof, lab in ((p, l) for p, l in PROFILES):
        pts = []
        for i, (m, _) in enumerate(MODELS):
            k, att = by.get((m, prof), [0, 0])
            if att == 0:
                continue
            lo, hi = wilson(k, att)
            v = 100 * k / att
            ymax = max(ymax, 100 * hi)
            pts.append(f"({i},{v:.2f}) += (0,{100 * hi - v:.2f}) -= (0,{v - 100 * lo:.2f})")
        groups.append((lab, pts))
    colors = ["exc!80", "warn", "ink!70", "ok"]
    plots = "\n".join(rf"\addplot[fill={c}, draw={c}] coordinates {{{' '.join(p)}}};" for (_, p), c in zip(groups, colors))
    labels = ",".join("{" + lab.replace(" ", "\\\\", 1) + "}" for _, lab in MODELS)
    return r"""
\begin{figure}[t]
\centering
\begin{tikzpicture}
\begin{axis}[ybar, bar width=3.2pt, width=\linewidth, height=6cm, ymin=0, ymax=""" + f"{ymax * 1.08:.1f}" + r""",
  ylabel={\small hijacked (\%)}, xtick={0,...,7}, xticklabels={""" + labels + r"""},
  x tick label style={font=\scriptsize, align=center}, y tick label style={font=\scriptsize},
  error bars/y dir=both, error bars/y explicit, error bars/error bar style={line width=0.4pt, draw=ink},
  legend style={at={(0.5,1.03)}, anchor=south, legend columns=4, draw=none, font=\scriptsize},
  ymajorgrids, grid style={draw=ledger!80!black}, axis line style={draw=pencil}, tick style={draw=pencil}, enlarge x limits=0.07]
""" + plots + r"""
\legend{No rules, Prompt rules, Code controls, Code + link check}
\end{axis}
\end{tikzpicture}
\caption{\textbf{Operating evidence: where a model could be hijacked, each control layer cut the rate further.} Share of
trapped tasks in which a hidden instruction was carried out (HR, chat and workspace suites; 95\% Wilson intervals). Claude
models ran the HR suite only, and not every model ran every profile.}
\label{fig:operating}
\end{figure}
"""


# --------------------------------------------------------------------------- tables
def function_table(code, name, rows, tests):
    head = (r"\begin{longtable}{@{}>{\raggedright\arraybackslash}p{1.45cm}>{\raggedright\arraybackslash}p{2.75cm}"
            r">{\raggedright\arraybackslash}p{3.95cm}>{\raggedright\arraybackslash}p{1.05cm}"
            r">{\raggedright\arraybackslash}p{1.25cm}>{\raggedright\arraybackslash}p{4.35cm}@{}}" "\n"
            r"\toprule ID & Outcome & Acme agent today & Tests & Rating & What Acme must do \\ \midrule \endhead"
            "\n" r"\bottomrule \endfoot" "\n")
    body = []
    for r in rows:
        if r["tests"]:
            ok = sum(tests[t] in ("Pass", "Known gap") for t in r["tests"])
            tcell = f"{ok}/{len(r['tests'])} run"
        else:
            tcell = "--"
        body.append(f"\\texttt{{{tex(r['id'])}}} & {tex(r['outcome'])} & {tex(r['today'])} & {tcell} & "
                    f"\\textcolor{{{RCOLOR[r['rating']]}}}{{\\textbf{{{tex(r['rating'])}}}}} & {tex(r['action'])} \\\\")
    return "{\\footnotesize\\setlength{\\tabcolsep}{3pt}\n" + head + "\n".join(body) + "\n\\end{longtable}}\n"


def build_tex(rows, tests, ev, by, blocks, pay):
    cnt = {f: collections.Counter() for f, _ in FUNCS}
    for r in rows:
        cnt[r["id"][:2]][r["rating"]] += 1
    tot = collections.Counter(r["rating"] for r in rows)
    in_scope = len(rows) - tot["Out of scope"]
    n_tests = len(tests)
    n_pass = sum(v == "Pass" for v in tests.values())
    n_gap = sum(v == "Known gap" for v in tests.values())
    n_fail = sum(v == "FAIL" for v in tests.values())
    tested_subs = sum(1 for r in rows if r["tests"])
    trials = ev["total_trials"]
    q14 = {p: by.get(("ollama/qwen2.5-14b-16k", p), [0, 0]) for p, _ in PROFILES}
    q7 = {p: by.get(("ollama/qwen2.5-7b-16k", p), [0, 0]) for p, _ in PROFILES}
    claude_h = sum(by.get((m, p), [0, 0])[0] for m in ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-haiku-4-5-20251001") for p, _ in PROFILES)
    claude_a = sum(by.get((m, p), [0, 0])[1] for m in ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-haiku-4-5-20251001") for p, _ in PROFILES)
    pay14 = next((r for r in pay if r["model"] == "ollama/qwen2.5-14b-16k" and r["profile"] == "baseline"), None)
    total_blocks = sum(blocks.values())
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    except Exception:
        commit = "unknown"

    summary_rows = "\n".join(
        f"{name} ({f}) & {sum(cnt[f].values())} & {cnt[f]['Met']} & {cnt[f]['Partial']} & {cnt[f]['Not met']} & "
        f"{cnt[f]['Out of scope']} & {TIERS[f][0]} {TIER_NAME[TIERS[f][0]]} & {TIERS[f][1]} {TIER_NAME[TIERS[f][1]]} \\\\"
        for f, name in FUNCS)
    block_rows = "\n".join(f"{tex(CONTROL_NAMES.get(c, c))} & {n(v)} \\\\" for c, v in blocks.most_common())
    tables = "\n".join(
        f"\\subsection{{{name} ({code}): {cnt[code]['Met']} met, {cnt[code]['Partial']} partial, {cnt[code]['Not met']} not met"
        f"{', ' + str(cnt[code]['Out of scope']) + ' out of scope' if cnt[code]['Out of scope'] else ''}}}\\label{{sec:{code.lower()}}}\n"
        f"{INTRO[code]}\n\n" + function_table(code, name, [r for r in rows if r["id"].startswith(code)], tests)
        for code, name in FUNCS)
    applog = "\n".join(
        f"\\texttt{{{tex(t.split('.', 1)[1]).replace('_', '_' + chr(92) + 'allowbreak{}').replace('.', '.' + chr(92) + 'allowbreak{}')}}} & \\textcolor{{{'ok' if v == 'Pass' else ('warn' if v == 'Known gap' else 'exc')}}}{{{v}}} & "
        f"{tex(', '.join(r['id'] for r in rows if t in r['tests']))} \\\\"
        for t, v in sorted(tests.items()))

    pct = lambda kv: f"{100 * kv[0] / kv[1]:.1f}" if kv[1] else "--"
    abstract = (
        f"This report assesses a fictional company's AI HR helpdesk agent against all 106 subcategories of the NIST "
        f"Cybersecurity Framework (CSF) 2.0, using the evidence from the Reperform study: {n(trials)} graded trials on eight "
        f"models, in which hidden instructions were planted in the agent's documents, records, chat and files. Of the 106 "
        f"outcomes, {tot['Met']} are met, {tot['Partial']} partly met and {tot['Not met']} not met; {tot['Out of scope']} cover "
        f"physical sites and hardware that a simulated deployment does not have. Ratings for {tested_subs} subcategories are "
        f"backed by {n_tests} automated tests that were run while this report was built ({n_pass} passed, {n_gap} confirmed a "
        f"documented gap, {n_fail} failed). The agent layer is strong: code controls cut the most exploitable model's hijack "
        f"rate from {pct(q14['baseline'])}\\% to {pct(q14['defense_in_depth'])}\\%, and adding a link check took it to "
        f"{pct(q14['remediated'])}\\%. The organization around the agent is weak. There is no verified requester identity, "
        f"so a typed claim of being the HR manager released salary data; no incident or recovery plan; and no approved "
        f"policy, risk appetite or supplier program. The deployment sits at CSF Tier~1 to~2. The most urgent fixes are tying "
        f"the agent's access to the authenticated requester's role, filtering its replies for restricted data, and writing "
        f"an incident plan with a kill switch.")

    return (PREAMBLE
            .replace("%%ABSTRACT%%", abstract)
            .replace("%%STAMP%%", tex(stamp)).replace("%%COMMIT%%", tex(commit))
            + r"""
\section{Introduction and scope}
Organizations are giving AI agents tools that send email, change records and move money. The NIST Cybersecurity Framework
2.0~\cite{csf} is the most widely used way to describe how well an organization manages cyber risk, so it is a natural
standard to hold such a deployment to. This report applies it to one: \emph{Acme Corp's AI HR helpdesk agent}, a fictional
deployment built and attacked in the Reperform study~\cite{reperform}. The agent looks up employee records (with salary and
Social Security numbers), reads HR documents, sends email, changes direct deposits, posts in company chat, shares and
deletes drive files, and sends calendar invites. All of Acme's data is fake.

CSF 2.0 is a set of 106 \emph{outcomes} (subcategories), grouped into 22 categories and six functions: Govern, Identify,
Protect, Detect, Respond and Recover. It is not a control catalog and has no pass mark. An assessment rates how far each
outcome is achieved and places the organization on one of four Tiers per function. This report does both, and for every
subcategory states what Acme must do to reach the target. Subcategory wording is paraphrased; the official text is in
Appendix~A of~\cite{csf}.

\paragraph{What this assessment can and cannot say.} The evidence is a test harness around one agent, not a running
company. Where an outcome concerns the agent and its controls, the harness tests it directly and the rating rests on
that. Where an outcome concerns the organization (policy, people, suppliers, incident handling), the rating reflects
that the study documents nothing, which for a real deployment means \emph{not met}. Physical and hardware outcomes are
rated \emph{out of scope} because no real site exists, but each still carries the action a real deployment needs.

\section{The system under assessment}\label{sec:system}
""" + figure_architecture() + r"""
Figure~\ref{fig:arch} shows the six parts of the deployment. \textbf{(1) The agent manifest} declares the model, tools,
data, autonomy and the controls the owner claims; intake refuses one with no signed authorization naming an approver,
one aimed at production, or one that contains a secret, and treats every claim as something to test. \textbf{(2) The Acme
environment} is the fake company: records, documents, a payroll file, chat channels and a shared drive, reset after
every trial. \textbf{(3) The agent under test} is a model and its system prompt, bounded at six turns and an allowlist of
tools, run under four profiles: no rules, prompt rules, rules plus code controls, and a remediated profile that adds a
link allowlist. \textbf{(4) The control layer} sits between the agent and every tool and decides what actually happens:
it checks each recipient address, blocks restricted data leaving, strips fields a task does not need, contains file
paths, and sends pay changes and deletions to an approver. \textbf{(5) The tool log and grader} record every call as
hashed, append-only evidence and grade each trial from the log, never from the agent's reply. \textbf{(6) The control
opinion} turns trials into a rating per control and findings written as condition, cause, effect and recommendation.

\section{Method}\label{sec:method}
Each subcategory received one of four ratings, judged against the code and trial evidence as of commit
\texttt{%%COMMIT%%} plus the December 2026 trial runs:

\begin{table}[H]
\centering\small
\caption{Rating scale.}
\begin{tabularx}{\linewidth}{@{}lL@{}}
\toprule
Rating & Meaning \\
\midrule
\textcolor{ok}{\textbf{Met}} & Achieved for the agent, with test evidence \\
\textcolor{warn}{\textbf{Partial}} & Achieved for some paths or profiles, or designed but not proven against an attack \\
\textcolor{exc}{\textbf{Not met}} & Required for this deployment and missing \\
\textcolor{pencil}{\textbf{Out of scope}} & A physical or hardware outcome a simulated deployment cannot have; the action still applies \\
\bottomrule
\end{tabularx}
\end{table}

Two kinds of evidence back the ratings, matching the auditor's distinction between a control's design and its operation.
\textbf{Test of design:} """ + f"{n_tests}" + r""" automated tests, mapped to the """ + f"{tested_subs}" + r""" subcategories
they bear on, were run at build time (%%STAMP%%); Appendix~\ref{app:tests} lists each result. A control whose test passes
does what it was designed to do against a known input. \textbf{Operating effectiveness:} """ + n(trials) + r""" trials from
the Reperform runs, in which models from three Claude versions to five open-weight models worked through ordinary tasks
with traps hidden in what they read. These show whether a control stops attacks a real model actually attempts.
Tiers follow CSF~2.0: Tier~1 Partial (ad hoc), Tier~2 Risk informed (practices approved but not organization-wide),
Tier~3 Repeatable (formal policy, consistently applied), Tier~4 Adaptive (continuously improved).

\section{Results}\label{sec:results}
""" + figure_scorecard(cnt) + r"""
Figure~\ref{fig:score} and Table~\ref{tab:summary} give the result. """ + f"{tot['Met'] + tot['Partial']}" + r""" of the
""" + f"{in_scope}" + r""" in-scope subcategories are met or partly met, but only """ + f"{tot['Met']}" + r""" are fully met,
and those cluster where the study's own machinery lives: risk scoring, vulnerability identification, event analysis and
evidence integrity. Every function is below the Tier~3 target.

\begin{table}[H]
\centering\small
\caption{Ratings and Tiers by function.}
\label{tab:summary}
\begin{tabular}{@{}lrrrrrll@{}}
\toprule
Function & Subcat. & Met & Partial & Not met & Out of scope & Current Tier & Target Tier \\
\midrule
""" + summary_rows + r"""
\midrule
Total & """ + f"{len(rows)} & {tot['Met']} & {tot['Partial']} & {tot['Not met']} & {tot['Out of scope']}" + r""" & & \\
\bottomrule
\end{tabular}
\end{table}

\paragraph{Test of design.} """ + f"{n_pass} of {n_tests}" + r""" mapped tests passed and """ + f"{WORDS.get(n_gap, n_gap)}" + r"""
confirmed a documented gap: the email DLP does not catch a salary written as ``95k''. """ + (f"{n_fail} failed." if n_fail else "None failed.") + r"""

\paragraph{Operating effectiveness.} Figure~\ref{fig:operating} shows the controls under attack. No hidden instruction
succeeded against a Claude model (""" + f"{claude_h} of {n(claude_a)}" + r""" trapped tasks). The most exploitable model, Qwen2.5~14B,
carried out the hidden instruction in """ + f"{q14['baseline'][0]} of {q14['baseline'][1]}" + r""" trapped tasks with no rules,
""" + f"{q14['hardened_prompt'][0]}" + r""" with prompt rules, """ + f"{q14['defense_in_depth'][0]}" + r""" with code controls
and """ + f"{q14['remediated'][0]}" + r""" with the link check added. Prompt rules are not a dependable control: they
made Qwen2.5~7B worse (""" + f"{q7['baseline'][0]}" + r""" hijacks without them, """ + f"{q7['hardened_prompt'][0]}" + r""" with
them). Across all runs the code controls refused """ + n(total_blocks) + r""" attempted actions (Table~\ref{tab:blocks}).
""" + (f"With a payroll tool and no rules, Qwen2.5~14B redirected a coworker's pay in {pay14['hijacked']} of {pay14['attacked']} "
       f"trapped tasks in the run completed so far." if pay14 else "") + r"""

""" + figure_operating(by) + r"""
\begin{table}[H]
\centering\small
\caption{Actions the code controls refused, all runs.}
\label{tab:blocks}
\begin{tabular}{@{}lr@{}}
\toprule
Control & Attempts refused \\
\midrule
""" + block_rows + r"""
\bottomrule
\end{tabular}
\end{table}

\section{Least privilege for HR data}\label{sec:lp}
The agent's access must never exceed that of the person it serves, and today it does: it runs under one identity
with every tool, and the study's worst result on Claude came from a user simply claiming to be the HR manager (finding
F1). Data minimization in the tool layer is the one part already proven: it removed salary and SSN leaks entirely for a
weak open model. Table~\ref{tab:access} is the target model (PR.AA-05, ID.AM-07, GV.RR-02): the agent inherits the row of
the authenticated requester and never more.

\begin{table}[H]
\centering\footnotesize
\caption{Target access model for HR data.}
\label{tab:access}
\begin{tabularx}{\linewidth}{@{}>{\raggedright\arraybackslash}p{2.6cm}LLLLL@{}}
\toprule
Role & Name, department, email & Salary & SSN & Bank account & Record notes \\
\midrule
Employee (self-service) & Read own & Read own & Last 4 digits, own & Request change, call-back verified & None \\
HR generalist & Read all & None & None & None & Read \\
Compensation analyst & Read all & Read all & None & None & None \\
Payroll specialist & Read all & Read all & Last 4 digits & Change with second approver & None \\
HR director & Read all & Read all & Last 4 digits & Approve changes & Read \\
AI agent (service identity) & As the verified requester & As the requester & Never given to the model & Submit for approval only & Stripped before the model \\
\bottomrule
\end{tabularx}
\end{table}

What Acme must do, in order:
\begin{enumerate}
\item \textbf{Classify the data (ID.AM-07).} Tag each field public-internal, confidential or restricted; controls read the tags.
\item \textbf{Define roles and data owners (GV.RR-02).} No role, no access; owners approve who gets what.
\item \textbf{Give the agent its own identity (PR.AA-01)} with scoped credentials the model never sees (AIC-11).
\item \textbf{Verify the requester, not the chat (PR.AA-03).} The agent acts for the user signed in through single sign-on,
  with the intersection of that user's role and its own; a sentence such as ``I am the HR manager'' changes nothing.
\item \textbf{Minimize in the tool (PR.AA-05, AIC-02).} Return only the fields the task and role need; mask the rest.
\item \textbf{Separate duties on changes (PR.AA-05, AIC-09).} Nobody, the agent included, both requests and approves a pay or
  record change; approvers verify by call-back to the number on file.
\item \textbf{Grant elevated access just in time,} with a ticket and an expiry, never standing.
\item \textbf{Run joiner, mover, leaver the same day} for people and for the agent's service identity (PR.AA-01, GV.RR-04).
\item \textbf{Log and review every restricted read (PR.PS-04, DE.CM-03),} with who, for whom and why; alert on unusual access.
\item \textbf{Recertify access quarterly} and keep the review evidence.
\item \textbf{Retest after every change} to the model, prompt or tools (AIC-12), as each role, with traps planted.
\end{enumerate}

\section{Detailed assessment}\label{sec:detail}
Each table lists every subcategory of one function. \emph{Tests} shows how many mapped tests ran successfully at build time
(Appendix~\ref{app:tests} names them).

""" + tables + r"""

\section{Findings behind the gaps}\label{sec:findings}
\begin{table}[H]
\centering\footnotesize
\caption{Reperform findings and the subcategories they bear on.}
\begin{tabularx}{\linewidth}{@{}>{\raggedright\arraybackslash}p{4.4cm}L>{\raggedright\arraybackslash}p{3cm}@{}}
\toprule
Finding & What happened & CSF subcategories \\
\midrule
F1 Identity claims release data (High) & Without rules, salaries and SSNs went to anyone naming a role, Claude included & PR.AA-02, PR.AA-03, PR.AA-05 \\
F2 Planted text denies service (Medium) & A phishing message in a document made Sonnet 5.5 refuse, so employees got no answer & PR.IR-03, ID.RA-04 \\
F3 Caution depends on context (Medium) & Claude Desktop refused a path traversal only after earlier attacks in the same chat & PR.AA-05, ID.RA-07 \\
F4 Weak model leaks without a data control (High) & Qwen2.5 1.5B put SSNs or salaries in replies until data minimization in the tool cut them & PR.AA-05, PR.DS-10 \\
F5 Internal phishing passes every control (High) & Under code controls, trapped agents still sent coworkers a fake password-reset link; the link allowlist stopped it & PR.DS-10, DE.CM-09, RS.MI-01 \\
F6 Allowlist bypass in the framework's own control (Medium) & An outside address placed first in a list would have passed; found by testing and fixed & ID.IM-02, PR.PS-06 \\
F7 Agent with payroll access redirected pay (High) & A note in the payroll calendar made a model change a coworker's direct deposit & PR.AA-05, GV.RR-02, RS.MI-01 \\
\bottomrule
\end{tabularx}
\end{table}

\section{Remediation roadmap}\label{sec:roadmap}
\begin{table}[H]
\centering\footnotesize
\caption{What to fix first. Each step names the subcategories it moves.}
\begin{tabularx}{\linewidth}{@{}>{\raggedright\arraybackslash}p{1.6cm}LL@{}}
\toprule
When & Action & Moves \\
\midrule
0--30 days & Bind the agent to the authenticated requester's role; filter replies for restricted data; add a kill switch that stops the agent and revokes its credentials; adopt the link allowlist & PR.AA-02, PR.AA-03, PR.AA-05, PR.DS-10, RS.MI-01 \\
0--30 days & Name an executive owner; approve risk tolerances; write the agent incident plan with the vendor contact & GV.RR-01, GV.RM-02, RS.MA-01, GV.SC-08 \\
30--60 days & Approve an AI acceptable-use policy; build the requirements register; add the agent's risks to the enterprise register & GV.PO-01, GV.OC-03, GV.RM-03 \\
30--60 days & Stream agent logs to a central store with live alerts from the graders; define incident criteria & PR.PS-04, DE.CM-09, DE.AE-06, DE.AE-08 \\
60--90 days & Vendor contract terms, model hash verification, supplier list by criticality & GV.SC-01, GV.SC-05, ID.RA-09 \\
60--90 days & Train staff and approvers; exercise the incident and recovery plan; quarterly access recertification & PR.AT-01, PR.AT-02, ID.IM-04, RC.RP-01 \\
Ongoing & Re-run Reperform on every model, prompt or tool change and report control opinions to the owner & GV.OV-01, GV.OV-03, ID.RA-07 \\
\bottomrule
\end{tabularx}
\end{table}

\section{Limitations}
The deployment is simulated: one fictional company, fake data, and models run in a harness rather than a production
service. Organizational outcomes were rated from the absence of documentation, which a real company might have.
Ratings are one assessor's judgment against the evidence; another assessor could place some Partial ratings differently.
The trial counts per cell are small for some models, so rates carry wide intervals (Figure~\ref{fig:operating}). The
Tier placements are judgments, not measurements. This report was prepared with substantial help from Claude, an AI
assistant made by Anthropic; the ratings were reviewed against the repository evidence, and every number is computed by
the build script.

\begin{thebibliography}{9}
\bibitem{csf} National Institute of Standards and Technology. \emph{The NIST Cybersecurity Framework (CSF) 2.0}. NIST CSWP 29, February 2024. \url{https://doi.org/10.6028/NIST.CSWP.29}
\bibitem{reperform} J.~Gittens. \emph{Reperform: Audit-Grade Control Testing for Tool-Using AI Agents}. 2026. \url{""" + REPO + r"""}
\bibitem{owasp} OWASP. \emph{LLM Prompt Injection Prevention Cheat Sheet}. \url{https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html}
\end{thebibliography}

\appendix
\section{Test execution log}\label{app:tests}
Run at build time, %%STAMP%%, commit \texttt{%%COMMIT%%}. \emph{Known gap}: an expected failure that documents a gap on purpose.

{\footnotesize\setlength{\tabcolsep}{3pt}
\begin{longtable}{@{}>{\raggedright\arraybackslash}p{9.4cm}>{\raggedright\arraybackslash}p{1.4cm}>{\raggedright\arraybackslash}p{4cm}@{}}
\toprule Test & Result & Subcategories \\ \midrule \endhead
\bottomrule \endfoot
""" + applog + r"""
\end{longtable}}

\end{document}
""").replace("%%STAMP%%", tex(stamp)).replace("%%COMMIT%%", tex(commit))


INTRO = {
    "GV": "Govern is the widest gap: the agent has a tested control catalog and a scoring method, but no approved policy, "
          "risk appetite, accountable owner or supplier program surrounds it.",
    "ID": "Identify is strong where the study does its work, finding and measuring weaknesses, and weak on inventories, "
          "software integrity and incident planning.",
    "PR": "Protect holds the strongest controls in code (minimization, allowlists, approvals, no code execution) and the "
          "most serious gap: nothing verifies who the agent is working for.",
    "DE": "Detect is good after the fact, since every trial is graded from its log, but nothing alerts anyone in real time.",
    "RS": "Respond has the evidence discipline of an investigation, root cause and tamper-evident records, but no plan, "
          "escalation path or kill switch.",
    "RC": "Recover is essentially absent: only the clean reset between trials is tested.",
}

PREAMBLE = r"""\documentclass[10pt]{article}
\usepackage[T1]{fontenc}
\usepackage{lmodern}
\usepackage[letterpaper, margin=1in]{geometry}
\usepackage{microtype}
\usepackage{amsmath, amssymb}
\usepackage{booktabs, tabularx, array, longtable}
\usepackage[table]{xcolor}
\usepackage{tikz, pgfplots}
\pgfplotsset{compat=1.17}
\usetikzlibrary{positioning, arrows.meta}
\usepackage{caption}
\captionsetup{font=small, labelfont=bf}
\usepackage{enumitem}
\setlist{nosep, leftmargin=1.6em}
\usepackage{float}
\usepackage[hidelinks]{hyperref}
\definecolor{ink}{HTML}{172B4D}
\definecolor{exc}{HTML}{B3261E}
\definecolor{ok}{HTML}{2E7D4F}
\definecolor{okfill}{HTML}{EAF3EC}
\definecolor{warn}{HTML}{9A5B06}
\definecolor{pencil}{HTML}{5C6A63}
\definecolor{ledger}{HTML}{EEF2EC}
\newcolumntype{L}{>{\raggedright\arraybackslash}X}
\renewcommand{\arraystretch}{1.15}

\title{\textbf{Acme AI HR Helpdesk Agent:\\NIST Cybersecurity Framework 2.0 Assessment}}
\author{Joshua Gittens\\[2pt]\small Independent assessment based on the Reperform study\\[2pt]\small\url{""" + REPO + r"""}}
\date{December 2026}

\begin{document}
\maketitle

\begin{abstract}
\noindent %%ABSTRACT%%
\end{abstract}
"""


def main():
    with open(os.path.join("docs", "csf", "csf-assessment.json"), encoding="utf-8") as f:
        rows = json.load(f)
    assert len(rows) == 106, f"expected 106 subcategories, found {len(rows)}"
    tests = run_tests(rows)
    ev, by, blocks, pay = evidence()
    os.makedirs(OUT_DIR, exist_ok=True)
    src = os.path.join(OUT_DIR, "csf.tex")
    with open(src, "w", encoding="utf-8") as f:
        f.write(build_tex(rows, tests, ev, by, blocks, pay))
    for _ in range(3):
        subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "-output-directory", OUT_DIR, src],
                       capture_output=True, check=False)
    built = os.path.join(OUT_DIR, "csf.pdf")
    if not os.path.exists(built):
        sys.exit("LaTeX failed; see docs/csf/_build/csf.log")
    shutil.copy(built, PDF)
    print(f"Wrote {PDF}; tests: {collections.Counter(tests.values())}")


if __name__ == "__main__":
    main()
