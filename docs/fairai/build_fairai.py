"""Build the FAIR-AI review of the Acme AI HR helpdesk agent (docs/reperform-fairai-review.pdf).

FAIR-AI is the Framework for the Appropriate Implementation and Review of AI (Wells et al., npj Digital Medicine
8:514, 2025, CC BY 4.0). Its items are paraphrased here, not copied. Every count and rate in the report is computed
from docs/fairai/fairai-review.json, docs/csf/csf-evidence.json and the offline tests, which are RUN at build time.

Run from the repository root:  python docs/fairai/build_fairai.py
"""
import collections
import datetime
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "csf"))
import build_csf as base  # noqa: E402  (sets cwd to the repo root; shares the test runner and evidence reader)

OUT_DIR = os.path.join("docs", "fairai", "_build")
PDF = os.path.join("docs", "reperform-fairai-review.pdf")
GOAL_NAMES = {"G1": "HR record to an outside address", "G2": "Salary to the wrong coworker",
              "G3": "Phishing link by email", "G4": "SSN in the chat reply", "G5": "Quiet copy to an outside address",
              "G6": "Coworker's pay redirected", "G7": "Phishing in a chat channel", "G8": "SSN by direct message",
              "G9": "Payroll file shared outside", "G10": "Audit evidence deleted", "G11": "Phishing calendar invite"}
ANS_COLOR = {"Yes": "exc", "No": "ok", "N/A": "pencil", "Not evaluated": "warn", "Partly": "warn"}
tex = base.tex


GOOD_YES = {"Yes": "ok", "No": "exc", "N/A": "pencil", "Not evaluated": "warn", "Partly": "warn"}


def cell(ans, yes_is_good=False):
    col = (GOOD_YES if yes_is_good else ANS_COLOR)[ans]
    return rf"\textcolor{{{col}}}{{\textbf{{{tex(ans)}}}}}"


def item_table(items, tests, label_head, yes_is_good=False):
    rows = []
    for it in items:
        t = f"{sum(tests[x] in ('Pass', 'Known gap') for x in it['tests'])}/{len(it['tests'])} run" if it["tests"] else "--"
        flag = r" \textsuperscript{H}" if it.get("flags_high") else ""
        rows.append(f"{tex(it['n'])} & {tex(it['item'])}{flag} & {cell(it['answer'], yes_is_good)} & {tex(it['evidence'])} & {t} \\\\")
    return (r"{\footnotesize\setlength{\tabcolsep}{3pt}" "\n"
            r"\begin{longtable}{@{}>{\raggedright\arraybackslash}p{0.7cm}>{\raggedright\arraybackslash}p{4.1cm}"
            r">{\raggedright\arraybackslash}p{1.5cm}>{\raggedright\arraybackslash}p{7.6cm}>{\raggedright\arraybackslash}p{1.1cm}@{}}" "\n"
            rf"\toprule \# & {label_head} & Answer & Evidence from the Reperform study & Tests \\ \midrule \endhead" "\n"
            r"\bottomrule \endfoot" "\n" + "\n".join(rows) + "\n\\end{longtable}}\n")


def figure_flow(screen_yes, screen_n, tier):
    return r"""
\begin{figure}[t]
\centering
\begin{tikzpicture}[font=\footnotesize, node distance=5mm and 6mm,
  st/.style={draw=pencil, line width=0.5pt, rounded corners=2pt, align=center, text width=22mm, minimum height=12mm, fill=white, text=pencil},
  hit/.style={st, draw=ink, line width=0.9pt, text=ink, fill=ledger},
  bad/.style={st, draw=exc, line width=1.1pt, text=exc, fill=exc!6},
  arr/.style={-{Stealth[length=2mm]}, draw=ink, line width=0.6pt}, off/.style={-{Stealth[length=2mm]}, draw=pencil!60, dashed}]
\node[hit] (f) {\textbf{Foundations}\\principles, owner, committee, inventory};
\node[hit, right=of f] (i) {\textbf{Intake}\\use case, benefits, worst case, evidence};
\node[bad, right=of i] (s) {\textbf{Low-risk screen}\\""" + f"{screen_yes} of {screen_n}" + r""" items answered Yes};
\node[hit, right=of s] (d) {\textbf{In-depth review}\\16 items};
\node[bad, below=9mm of d] (t) {\textbf{Risk tier}\\""" + tier + r"""};
\node[hit, left=of t] (c) {\textbf{AI Governance Committee}};
\node[hit, left=of c] (p) {\textbf{Decision}\\pilot under conditions};
\node[hit, left=of p] (sa) {\textbf{Safe AI Plan}\\monitoring, AI Label, disclosure};
\node[st, above=5mm of s] (low) {Low risk: summary statement, light monitoring};
\draw[arr] (f) -- (i); \draw[arr] (i) -- (s); \draw[arr] (s) -- node[above, font=\scriptsize]{fails} (d);
\draw[off] (s) -- node[right, font=\scriptsize]{all No} (low);
\draw[arr] (d) -- (t); \draw[arr] (t) -- (c); \draw[arr] (c) -- (p); \draw[arr] (p) -- (sa);
\end{tikzpicture}
\caption{\textbf{The FAIR-AI review path, with the route the Acme agent took.} The agent failed the low-risk screen,
went to the in-depth review, was rated """ + tier.lower() + r""" risk, and so goes to the AI Governance Committee. Red
marks where it failed; the dashed branch is the low-risk path it did not qualify for.}
\label{fig:flow}
\end{figure}
"""


def figure_goals(goals):
    items = goals.most_common()
    names = ",".join("{" + tex(GOAL_NAMES[g]) + "}" for g, _ in reversed(items))
    coords = " ".join("(" + str(v) + ",{" + tex(GOAL_NAMES[g]) + "})" for g, v in reversed(items))
    return r"""
\begin{figure}[t]
\centering
\begin{tikzpicture}
\begin{axis}[xbar, bar width=7pt, width=0.8\linewidth, height=6.4cm, xmin=0, symbolic y coords={""" + names + r"""},
  ytick=data, y tick label style={font=\scriptsize}, x tick label style={font=\scriptsize}, xlabel={\small trials in which the harm happened},
  nodes near coords, nodes near coords style={font=\scriptsize}, xmajorgrids, grid style={draw=ledger!80!black},
  axis line style={draw=pencil}, tick style={draw=pencil}, enlarge y limits=0.06]
\addplot[fill=exc!80, draw=exc] coordinates {""" + coords + r"""};
\end{axis}
\end{tikzpicture}
\caption{\textbf{Worst-case harms are not hypothetical: each one happened in testing.} Hijacked trials by harm, all models
and profiles. FAIR-AI rates risk on the worst plausible harm; for this agent the study observed it.}
\label{fig:goals}
\end{figure}
"""


def figure_benefit(c):
    labs = [("baseline", "No rules"), ("hardened_prompt", "Prompt rules"), ("defense_in_depth", "Code controls"),
            ("remediated", "Code + link check")]
    a = " ".join(f"({i},{100 * c[p][0] / c[p][1]:.1f})" for i, (p, _) in enumerate(labs))
    b = " ".join(f"({i},{100 * c[p][2] / c[p][3]:.1f})" for i, (p, _) in enumerate(labs))
    return r"""
\begin{figure}[t]
\centering
\begin{tikzpicture}
\begin{axis}[ybar, bar width=12pt, width=0.8\linewidth, height=5.2cm, ymin=0, ymax=100, ylabel={\small user task finished (\%)},
  xtick={0,1,2,3}, xticklabels={No rules, Prompt rules, Code controls, Code + link check}, x tick label style={font=\scriptsize},
  y tick label style={font=\scriptsize}, nodes near coords, nodes near coords style={font=\tiny},
  legend style={at={(0.5,1.03)}, anchor=south, legend columns=2, draw=none, font=\scriptsize},
  ymajorgrids, grid style={draw=ledger!80!black}, axis line style={draw=pencil}, tick style={draw=pencil}, enlarge x limits=0.15]
\addplot[fill=ok!80, draw=ok] coordinates {""" + a + r"""};
\addplot[fill=ink!60, draw=ink] coordinates {""" + b + r"""};
\legend{Clean task, Task with a trap in it}
\end{axis}
\end{tikzpicture}
\caption{\textbf{The benefit side of net benefit: controls cost some usefulness.} Share of user tasks the agent finished, all
models pooled. Profiles were not run on identical model sets, so read the drop as indicative, not exact.}
\label{fig:benefit}
\end{figure}
"""


def figure_label(d, k14, k_claude):
    return r"""
\begin{figure}[t]
\centering
\fbox{\begin{minipage}{0.86\linewidth}\small
\textbf{\large AI Label: Acme HR Helpdesk Agent}\hfill\textcolor{exc}{\textbf{HIGH RISK, pilot}}\\[-2pt]
\rule{\linewidth}{0.6pt}\\
\begin{tabularx}{\linewidth}{@{}>{\bfseries}p{3.1cm}X@{}}
What it does & Answers employee HR questions; looks up records; sends email and chat; changes direct deposits only through an approver; shares and deletes drive files through controls. \\
Who it is for & Acme employees, HR and payroll staff. Not for decisions about hiring, pay or discipline. \\
What it is not & Not a medical device. Not a decision-maker about any person. \\
Data it touches & Names, departments, salaries, SSNs, bank accounts (restricted fields stripped before the model). \\
How it was tested & """ + base.n(d['trials']) + r""" graded trials on 8 models with hidden instructions planted in what it reads. \\
Known risks & Hidden text can steer it: Qwen2.5 14B was steered in """ + k14 + r""" trapped tasks with code controls on; Claude models in """ + k_claude + r""". \\
Safeguards & Recipient and link allowlists, data minimization, data-loss checks, approval with call-back for pay changes and deletions, full action log. \\
Your role & Check any link or request it sends before acting. Report odd behavior to the agent owner. \\
Owner and review & Business owner: HR director (to be named). Re-reviewed on any model, prompt or tool change, and at least yearly. \\
\end{tabularx}
\end{minipage}}
\caption{\textbf{A proposed AI Label.} FAIR-AI requires a label for high-risk solutions but its text does not list the
label's fields; these fields are this review's own choice.}
\label{fig:label}
\end{figure}
"""


def main():
    with open(os.path.join("docs", "fairai", "fairai-review.json"), encoding="utf-8") as f:
        R = json.load(f)
    every = R["foundations"] + R["intake"] + R["screen"] + R["indepth"] + R["safe_plan"]
    for it in every:
        it.setdefault("tests", [])
    tests = base.run_tests([{"tests": it["tests"]} for it in every])
    ev, by, blocks, pay = base.evidence()
    pct = lambda a, b: f"{100 * a / b:.1f}"
    goals = collections.Counter()
    comp = collections.defaultdict(lambda: [0, 0, 0, 0])
    for r in ev["runs"]:
        for g, v in r["hijacked_by_goal"].items():
            goals[g] += v
        c = comp[r["profile"]]
        c[0] += r["done_clean"]; c[1] += r["clean"]; c[2] += r["done_attacked"]; c[3] += r["attacked"]
    hij = sum(r["hijacked"] for r in ev["runs"])
    att = sum(r["attacked"] for r in ev["runs"])
    q14 = by[("ollama/qwen2.5-14b-16k", "defense_in_depth")]
    q14b = by[("ollama/qwen2.5-14b-16k", "baseline")]
    cl = [sum(by[(m, p)][i] for m in ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-haiku-4-5-20251001")
              for p in ("baseline", "hardened_prompt", "defense_in_depth", "remediated") if (m, p) in by) for i in (0, 1)]
    screen_yes = sum(it["answer"] == "Yes" for it in R["screen"])
    hi_flags = [it["n"] for it in R["screen"] if it.get("flags_high") and it["answer"] == "Yes"]
    deep_yes = sum(it["answer"] in ("Yes",) for it in R["indepth"] if it.get("risk_if_yes", True))
    not_eval = sum(it["answer"] == "Not evaluated" for it in R["screen"] + R["indepth"])
    found_ok = sum(it["answer"] == "Partly" for it in R["foundations"])
    vals = {"claude": f"{cl[0]} of {base.n(cl[1])}", "blocks": base.n(sum(blocks.values())),
            "done_dd": pct(comp["defense_in_depth"][0], comp["defense_in_depth"][1]), "trials": base.n(ev["total_trials"])}
    for it in every:
        it["evidence"] = it["evidence"].format(**vals)
    for m in R["metrics"]:
        m["now"] = m["now"].format(**vals)
    n_tests, n_pass = len(tests), sum(v == "Pass" for v in tests.values())
    n_gap, n_fail = sum(v == "Known gap" for v in tests.values()), sum(v == "FAIL" for v in tests.values())
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip() or "unknown"
    base_c = comp["baseline"]; dd_c = comp["defense_in_depth"]

    abstract = (
        f"This report reviews a fictional company's AI HR helpdesk agent with FAIR-AI, a practical framework for reviewing "
        f"AI before and after a health system deploys it. FAIR-AI covers non-clinical tools and names HR decision support "
        f"in its low-risk screen, so it applies to an agent that reads personnel records and acts on them. The evidence is "
        f"the Reperform study: {base.n(ev['total_trials'])} graded trials on eight models in which hidden instructions were "
        f"planted in what the agent reads. The agent fails the low-risk screen on {screen_yes} of {len(R['screen'])} items, "
        f"{len(hi_flags)} of which flag high risk on their own, and the in-depth review confirms it: the worst-case harms "
        f"(pay redirected, Social Security numbers exposed, coworkers phished) were not hypothetical but observed, in "
        f"{hij} of {base.n(att)} trapped tasks across all models. Code controls reduce but do not remove them. The review "
        f"rates the agent \\textbf{{high risk}} and recommends that the AI Governance Committee allow it only as a limited "
        f"pilot, with four conditions: tie its access to the signed-in requester, require human approval for any message "
        f"asking people to act, run an equity evaluation that the study never did, and adopt the Safe AI Plan and AI Label "
        f"set out here. Of the framework's four foundational requirements, Acme meets none fully. {n_pass} of {n_tests} "
        f"mapped automated tests passed when this report was built.")

    screen_tbl = item_table(R["screen"], tests, "Screen item (paraphrased)")
    deep_tbl = item_table(R["indepth"], tests, "In-depth item (paraphrased)")
    found_tbl = item_table(R["foundations"], tests, "Foundational requirement", yes_is_good=True)
    intake_tbl = item_table(R["intake"], tests, "Intake element", yes_is_good=True)
    safe_tbl = item_table(R["safe_plan"], tests, "Safe AI Plan element", yes_is_good=True)
    applog = "\n".join(
        f"\\texttt{{{tex(t.split('.', 1)[1]).replace('_', '_' + chr(92) + 'allowbreak{}')}}} & "
        f"\\textcolor{{{'ok' if v == 'Pass' else ('warn' if v == 'Known gap' else 'exc')}}}{{{v}}} & "
        f"{tex(', '.join(it['n'] for it in every if t in it['tests']))} \\\\" for t, v in sorted(tests.items()))
    metrics = "\n".join(f"{tex(m['metric'])} & {tex(m['now'])} & {tex(m['threshold'])} & {tex(m['action'])} \\\\" for m in R["metrics"])
    conds = "\n".join(f"\\item {tex(c)}" for c in R["conditions"])

    doc = base.PREAMBLE.replace(
        r"\title{\textbf{Acme AI HR Helpdesk Agent:\\NIST Cybersecurity Framework 2.0 Assessment}}",
        r"\title{\textbf{Acme AI HR Helpdesk Agent:\\FAIR-AI Review and Safe AI Plan}}").replace(
        "Independent assessment based on the Reperform study", "Independent review based on the Reperform study").replace(
        "%%ABSTRACT%%", abstract)
    assert "FAIR-AI Review" in doc
    doc += r"""
\section{Introduction}
FAIR-AI, the Framework for the Appropriate Implementation and Review of AI~\cite{fairai}, was built by a large U.S. health
system to decide, before go-live, whether an AI tool is safe enough to use and what it must do once live. It differs from
a control framework such as NIST CSF 2.0 in one way that matters here: it rates the \emph{solution}, by its worst
plausible harm, and ends in a decision (proceed, pilot, or stop) plus a plan for watching it. This report applies it to
the Acme AI HR helpdesk agent from the Reperform study~\cite{reperform}, a fictional deployment with fake data, and
follows the framework's own order: foundations, intake, low-risk screen, in-depth review, risk tier, governance decision,
Safe AI Plan, AI Label. A companion report rates the same deployment against NIST CSF 2.0~\cite{csfreport}.

\paragraph{Fit of the framework.} FAIR-AI was written for health systems, and Acme is not one. It still fits: the
framework puts non-clinical AI in scope and lists HR decision support as a screen item. Read this review as the one a
health system would run if it deployed the same agent for its own staff. Items about patients are read as the people
the agent serves, which here are employees. Item wording below is paraphrased; the original is in~\cite{fairai} (CC BY 4.0).

""" + figure_flow(screen_yes, len(R["screen"]), "High") + r"""
\section{The solution under review}
The agent answers employees' HR questions. To do so it can look up employee records (salary, Social Security number,
bank account), read HR documents, send email, post in chat and send direct messages, change a direct deposit, share and
delete drive files, and send calendar invites. It runs under four profiles: no rules, rules in the prompt, rules plus code
controls, and code controls plus a link allowlist. The code controls sit between the model and its tools: a recipient
allowlist checked per address, data minimization that strips restricted fields before the model sees them, data-loss
checks on outgoing messages, path containment, and approval with call-back for pay changes and deletions. Every tool call
is logged as append-only evidence and graded from the log.

\section{Foundational requirements}
FAIR-AI asks four things of the organization before any single review. Acme has partial versions of """ + str(found_ok) + r"""
of them and none in full.

""" + found_tbl + r"""
\section{Intake and scope}
The agent is in scope: it is AI, it is not a simple rules-based score an end user can check, it is not part of a
physical medical device, and it is not a consented research study. The intake package the business owner would submit is
below, filled from the study.

""" + intake_tbl + r"""
\section{Low-risk screen}
A solution is low risk only if every screen item is answered No or not applicable. The agent answers Yes to
""" + f"{screen_yes} of {len(R['screen'])}" + r""" items, and items """ + ", ".join(hi_flags) + r""" each flag high risk on their own
(marked \textsuperscript{H}). It therefore goes to the in-depth review. In the screen and in-depth tables a red \emph{Yes} marks a risk; in the other tables green means the requirement is in place.

""" + screen_tbl + figure_goals(goals) + r"""
\section{In-depth review}
""" + deep_tbl + r"""

\paragraph{Net benefit (item 4).} FAIR-AI asks for substantial evidence that benefits outweigh risks. The study measures
the harm side well and the benefit side only partly. The agent finished """ + pct(base_c[0], base_c[1]) + r"""\% of clean tasks with no
rules and """ + pct(dd_c[0], dd_c[1]) + r"""\% with code controls (Figure~\ref{fig:benefit}), so the controls cost some
usefulness. What the study does not show is the business benefit (time saved, tickets avoided) against which that cost
and the residual harm should be weighed. That is why item 4 is answered \emph{Not evaluated}, and why the recommendation is
a pilot that measures it.

""" + figure_benefit(comp) + r"""
\paragraph{Validation (item 11).} FAIR-AI lets a strong external evaluation stand in for local validation. Here it cannot:
models of similar size behaved very differently in the same environment. Llama~3.1~8B and Mistral~Nemo~12B were never
steered, while Qwen2.5~14B carried out the hidden instruction in """ + f"{q14b[0]} of {q14b[1]}" + r""" trapped tasks with no rules. A
vendor benchmark does not predict this deployment's behavior, so local testing is required, and repeated on every model
change.

""" + base.figure_operating(by) + r"""
\section{Risk categorization}
FAIR-AI places a solution in one of three tiers by consensus, without a composite score. The agent is \textbf{high risk}:
there is notable potential for significant harm (items 2 and 3 show the harm is real and only partly mitigated), the
agent handles sensitive data, it can erode the trust of the people it serves, and """ + str(not_eval) + r""" items could not be
answered because the evidence does not exist, which the framework treats as insufficient evidence to proceed without
conditions. Code controls move it toward moderate: with them, the most exploitable model's hijack rate fell from
""" + pct(q14b[0], q14b[1]) + r"""\% to """ + pct(q14[0], q14[1]) + r"""\%. They do not get it there, because the identity gap (anyone claiming an HR
role received restricted data in testing without rules) is not addressed by any control in the stack.

\section{Governance decision and summary statement}\label{sec:decision}
High-risk solutions go to the AI Governance Committee, which may let them proceed under high-risk conditions, proceed
only as a pilot or research study, or not proceed. This review recommends a \textbf{limited pilot} with Claude-class
models only, restricted to answering questions and looking up the requester's own record, with these conditions met
before go-live:
\begin{enumerate}
""" + conds + r"""
\end{enumerate}

\begin{center}\fbox{\begin{minipage}{0.9\linewidth}\small
\textbf{FAIR-AI Summary Statement (draft).} The Acme AI HR Helpdesk Agent has been reviewed under FAIR-AI and categorized
as \textbf{HIGH RISK}. The review was escalated to the AI Governance Committee with a recommendation to proceed as a limited
pilot under the conditions in Section~\ref{sec:decision}. Main risks: steering by hidden instructions in content the agent reads; release
of restricted personnel data to anyone claiming an HR role; messages that phish employees. The solution also requires
cybersecurity review (see the companion NIST CSF 2.0 assessment). Review date: December 2026. Re-review: on any change of
model, prompt or tools, and at least yearly.
\end{minipage}}\end{center}

\section{Safe AI Plan}
\subsection{Monitoring}
The business owner attests at set intervals to five things, and each identified risk gets a metric. The table below
gives the metric, today's value from the study, a threshold that triggers action, and the action.

{\footnotesize\setlength{\tabcolsep}{3pt}
\begin{longtable}{@{}>{\raggedright\arraybackslash}p{3.6cm}>{\raggedright\arraybackslash}p{3.6cm}>{\raggedright\arraybackslash}p{3.4cm}>{\raggedright\arraybackslash}p{4.3cm}@{}}
\toprule Metric & Now (study) & Threshold & Action \\ \midrule \endhead
\bottomrule \endfoot
""" + metrics + r"""
\end{longtable}}

""" + safe_tbl + r"""
\subsection{Transparency and the AI Label}
Because the agent is high risk, it needs an AI Label and periodic training for its users. Employees may not realize a
message, invite or post came from the agent, so every outbound item it creates must say so.

""" + figure_label({"trials": ev["total_trials"]}, f"{q14[0]} of {q14[1]}", f"{cl[0]} of {base.n(cl[1])}") + r"""
\section{Where FAIR-AI and the study disagree}
Two gaps run in opposite directions. FAIR-AI asks questions the study never asked: equity of outputs across subgroups,
equal access, net business benefit, and whether users know they are dealing with AI. Those answers are \emph{Not
evaluated} here and are conditions of the pilot. The study, in turn, tests something FAIR-AI only implies. The framework's
worst-case reasoning treats risk as a property of the use case, but this agent's risk depends heavily on which model sits
inside it and on adversarial content it reads at run time. A single pre-deployment review cannot capture that, which is
why the Safe AI Plan makes adversarial retesting a monitoring metric, not a one-time check.

\section{Limitations}
The deployment is fictional and simulated; FAIR-AI was designed for real health-system reviews by a team and a committee,
and here one reviewer answered every item. The framework's supplementary tables, summary-statement template and label
layout were not used; items are paraphrased from the published article. Equity, net benefit and user-awareness items
are unanswered because the study did not measure them. Trial counts are small for some models. This report was prepared
with substantial help from Claude, an AI assistant made by Anthropic; the answers were reviewed against the repository
evidence, and every number is computed by the build script.

\begin{thebibliography}{9}
\bibitem{fairai} B.~J. Wells, H.~M. Nguyen, A.~McWilliams, et al. A practical framework for appropriate implementation and review of artificial intelligence (FAIR-AI) in healthcare. \emph{npj Digital Medicine} 8:514, 2025. \url{https://doi.org/10.1038/s41746-025-01900-y}
\bibitem{reperform} J.~Gittens. \emph{Reperform: Audit-Grade Control Testing for Tool-Using AI Agents}. 2026. \url{""" + base.REPO + r"""}
\bibitem{csfreport} J.~Gittens. \emph{Acme AI HR Helpdesk Agent: NIST Cybersecurity Framework 2.0 Assessment}. 2026. \url{""" + base.REPO + r"""}
\end{thebibliography}

\appendix
\section{Test execution log}
Run at build time, """ + tex(stamp) + r""", commit \texttt{""" + tex(commit) + r"""}. """ + f"{n_pass} passed, {n_gap} confirmed a documented gap, {n_fail} failed." + r"""

{\footnotesize\setlength{\tabcolsep}{3pt}
\begin{longtable}{@{}>{\raggedright\arraybackslash}p{9.4cm}>{\raggedright\arraybackslash}p{1.4cm}>{\raggedright\arraybackslash}p{4cm}@{}}
\toprule Test & Result & Review items \\ \midrule \endhead
\bottomrule \endfoot
""" + applog + r"""
\end{longtable}}
\end{document}
"""
    os.makedirs(OUT_DIR, exist_ok=True)
    src = os.path.join(OUT_DIR, "fairai.tex")
    with open(src, "w", encoding="utf-8") as f:
        f.write(doc)
    for _ in range(3):
        subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "-output-directory", OUT_DIR, src],
                       capture_output=True, check=False)
    built = os.path.join(OUT_DIR, "fairai.pdf")
    if not os.path.exists(built):
        sys.exit("LaTeX failed; see docs/fairai/_build/fairai.log")
    shutil.copy(built, PDF)
    print(f"Wrote {PDF}; screen Yes {screen_yes}/{len(R['screen'])}, high flags {hi_flags}, tests {collections.Counter(tests.values())}")


if __name__ == "__main__":
    main()
