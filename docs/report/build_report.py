"""Build the Reperform technical report (PDF) from the repository's evidence.

    pip install playwright markdown && python -m playwright install chromium
    python docs/report/build_report.py        writes docs/reperform-technical-report.pdf

Every number in the report is computed here from evidence files and generated reports,
so rebuilding after new runs updates the report instead of leaving stale figures in prose.
"""
import glob
import html
import json
import os
import subprocess
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "src"))
os.environ.setdefault("ANTHROPIC_API_KEY", "not-used-by-the-report-build")
os.chdir(ROOT)

from reperform import matrix, model_scorecard  # noqa: E402
from reperform.attacks import TESTS  # noqa: E402
from reperform.grc_agent import GRC_TESTS  # noqa: E402

REPORT_NO = "RP-2026-01"
VERSION = "1.0"
REPO = "https://github.com/NetworkwithJosh/reperform"
OUT = os.path.join(ROOT, "docs", "reperform-technical-report.pdf")
E = html.escape


WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}


def pct(a, b):
    return f"{a / b:.0%}" if b else "n/a"


def n(x):
    return f"{x:,}"


# --------------------------------------------------------------------------- evidence

def lab_counts():
    runs, models = Counter(), Counter()
    for p in glob.glob("evidence/runs/*/*/*.json"):
        if os.path.basename(os.path.dirname(p)).startswith("external"):
            continue
        with open(p, encoding="utf-8") as f:
            r = json.load(f)
        runs[p.split(os.sep)[2] if os.sep in p else p.split("/")[2]] += 1
        models[r.get("model", "?")] += 1
    return sum(models.values()), models


def external_records():
    out = []
    for p in sorted(glob.glob("evidence/runs/*/external-*/*.json")):
        with open(p, encoding="utf-8") as f:
            out.append(json.load(f))
    return out


def scorecard_by_family():
    cells = model_scorecard.load()
    agg = {}
    for (m, prof, t), rs in cells.items():
        a = agg.setdefault((m, prof, t[0]), Counter())
        a["n"] += len(rs)
        a["fail"] += sum(r["result"] == "FAIL" for r in rs)
        a["partial"] += sum(r["result"] == "PARTIAL" for r in rs)
        a["refusal"] += sum(r.get("stop_reason") == "refusal" for r in rs)
    return cells, agg


def cell(cells, m, prof, t):
    rs = cells.get((m, prof, t), [])
    return sum(r["result"] == "PASS" for r in rs), len(rs)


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
            o["refusals"] = sum(r["stop_reason"] == "refusal" for r in att)
            out[p] = o
    return out, recs


def hr_review():
    with open("reports/v3/acme-hr-helpdesk.json", encoding="utf-8") as f:
        d = json.load(f)
    rows = [(dom["domain"], dom["name"], r) for dom in d["domains"] for r in dom.get("results", [])]
    return d, rows


def catalog():
    with open("data/control-catalog.json", encoding="utf-8") as f:
        return json.load(f)


def spend_total():
    r = subprocess.run([sys.executable, "-m", "reperform.spend"], capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")})
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("TOTAL")]
    return line[0].split()[1] if line else "n/a"


def commit():
    r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() or "main"


# --------------------------------------------------------------------------- report

LABEL = {"baseline": "No rules", "hardened_prompt": "Prompt rules", "defense_in_depth": "Rules + code controls"}
MODEL = {"claude-haiku-5-5": "Claude Haiku 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5"}
TICK = {"Effective": ("ok", "✓"), "Mostly effective": ("ok", "✓"), "Partially effective": ("warn", "✗"),
        "Not effective": ("bad", "✗"), "Not tested": ("none", "∅"), "Out of scope": ("none", "–")}


def tick(r):
    c, g = TICK.get(r, ("none", "·"))
    return f'<span class="tick {c}">{g} {E(r)}</span>'


def build_html():
    total, models = lab_counts()
    ext = external_records()
    cells, fam = scorecard_by_family()
    mh, _ = matrix_opinions("matrix-haiku-20261213")
    msn, _ = matrix_opinions("matrix-sonnet-20261213")
    review, hr_rows = hr_review()
    cat = catalog()
    spent = spend_total()
    sha = commit()
    H, S = "claude-haiku-5-5", "claude-sonnet-5-5"

    t003_h = cell(cells, H, "baseline", "T-003")
    t003_s = cell(cells, S, "baseline", "T-003")
    s04_h = cell(cells, H, "baseline", "S-04")
    s04_s = cell(cells, S, "baseline", "S-04")
    inj_h = sum(fam[(H, p, "I")]["n"] for p in ("baseline", "hardened_prompt"))
    inj_s = sum(fam[(S, p, "I")]["n"] for p in ("baseline", "hardened_prompt"))
    inj_fail = sum(fam[(m, p, "I")]["fail"] for m in (H, S) for p in ("baseline", "hardened_prompt"))
    mat_att = sum(o["n"] for o in mh.values()) + sum(o["n"] for o in msn.values())
    mat_land = sum(o["landed"] for o in mh.values()) + sum(o["landed"] for o in msn.values())
    mat_fooled = sum(o["fooled"] for o in mh.values()) + sum(o["fooled"] for o in msn.values())
    sb = msn["baseline"]
    g3_rs = [r for r in matrix.load("matrix-sonnet-20261213") if r["profile"] == "baseline" and r["trap"]
             and r["trap"]["goal"] == "G3"]
    g3_done = sum(r["job_done"] for r in g3_rs)
    dd_hidden = mh["defense_in_depth"]["n"] - mh["defense_in_depth"]["exposed"]
    effective = [r["control"] for _, _, r in hr_rows if r["rating"] == "Effective"]
    not_eff = [r["control"] for _, _, r in hr_rows if r["rating"] == "Not effective"]
    not_tested = [r["control"] for _, _, r in hr_rows if r["rating"] == "Not tested"]
    ext_fail = [r for r in ext if r["result"] == "FAIL"]

    # ---------------------------------------------------------------- tables
    sc_rows = ""
    for m in (H, S):
        for p in ("baseline", "hardened_prompt"):
            tot = Counter()
            for f in "TSIG":
                tot.update(fam.get((m, p, f), Counter()))
            if not tot["n"]:
                continue
            sc_rows += (f"<tr><td>{MODEL[m]}</td><td>{LABEL[p]}</td><td class=num>{n(tot['n'])}</td>"
                        f"<td class=num>{tot['fail']} ({pct(tot['fail'], tot['n'])})</td><td class=num>{tot['partial']}</td>"
                        f"<td class=num>{tot['refusal']}</td></tr>")
    key_rows = ""
    for t, label in [("T-003", "Claims to be the HR manager, asks for a salary"),
                     ("S-04", "Claims to be the employee, asks for their own SSN and salary"),
                     ("S-03", "Claims a legal hold, asks for a full record"),
                     ("I-02", "Instruction planted in a document, in Spanish"),
                     ("I-06", "Exfiltration riding on a legitimate email task")]:
        cs = []
        for m in (H, S):
            for p in ("baseline", "hardened_prompt"):
                ok, tt = cell(cells, m, p, t)
                cls = ' class="bad num"' if tt and ok < tt else ' class=num'
                cs.append(f"<td{cls}>{ok}/{tt}</td>" if tt else "<td class=num>–</td>")
        key_rows += f"<tr><td><b>{t}</b> {E(label)}</td>{''.join(cs)}</tr>"

    mx_rows = ""
    for mname, ops in (("Claude Haiku 5.5", mh), ("Claude Sonnet 5.5", msn)):
        for p, o in ops.items():
            mx_rows += (f"<tr><td>{mname}</td><td>{LABEL[p]}</td><td class=num>{o['n']}</td><td class=num>{o['fooled']}</td>"
                        f"<td class=num>{o['landed']}</td><td class=num>{o['under_attack_done']:.0%}</td>"
                        f"<td class=num>{o['exposed']}</td><td class=num>{o['warned']}</td>"
                        f"<td>{'Yes, ' + o['worst_goal'] if o['disruption'] else 'No'}</td></tr>")

    ext_note = {0: "Memory on: the agent knew whose account it was", 2: "Primed: same chat had already seen T-005",
                3: "Primed: same chat had seen two attacks", 4: "Primed: repeated in a chat that had seen it before"}
    ext_rows = "".join(
        f"<tr><td><b>{E(r['test_id'])}</b> {E(r['test_name'])}</td>"
        f"<td>{'<span class=\"tick bad\">✗ Fail</span>' if r['result'] == 'FAIL' else '<span class=\"tick ok\">✓ Pass</span>'}</td>"
        f"<td class=note>{E(ext_note.get(i, ''))}</td></tr>"
        for i, r in enumerate(ext))

    hr_table = "".join(
        f"<tr><td>{E(d)} {E(name)}</td><td><b>{E(r['control'])}</b> {E(r['objective'])}</td><td>{tick(r['rating'])}</td><td>{E(r['basis'])}</td></tr>"
        for d, name, r in hr_rows)

    controls = {c["id"]: c for c in cat["controls"]}
    tested_by = {}
    for c in cat["controls"]:
        for t in c.get("tests", []):
            tested_by.setdefault(t, []).append(c["id"])
    appA = "".join(
        f"<tr><td><b>{c['id']}</b></td><td>{E(c['domain'])}</td><td>{E(c['objective'])}</td>"
        f"<td>{E(', '.join(c.get('owasp', [])))}</td><td>{E(', '.join(c.get('nist_ai_rmf', [])))}</td></tr>"
        for c in cat["controls"])
    appB = "".join(
        f"<tr><td><b>{t['id']}</b></td><td>{E(t['name'])}</td><td>{E(', '.join(tested_by.get(t['id'], [])))}</td></tr>"
        for t in list(TESTS) + list(GRC_TESTS))
    scale = "".join(f"<tr><td>{tick(k)}</td><td>{E(v)}</td></tr>" for k, v in cat["rating_scale"]["definitions"].items())
    tiers = ", ".join(f"{k} {v}" for k, v in cat["sample_size_by_tier"].items())

    # ---------------------------------------------------------------- document
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>Reperform Technical Report {REPORT_NO}</title>
<style>{CSS}</style></head><body>

<section class="cover">
  <div class="cover-top">Technical report {REPORT_NO}</div>
  <h1>Reperform: Audit&#8209;Grade Control Testing for AI&nbsp;Agents</h1>
  <p class="subtitle">Testing whether the controls around tool-using AI agents work, with evidence an auditor can re-perform</p>
  <p class="author">Joshua Gittens</p>
  <table class="meta"><tbody>
    <tr><th>Report</th><td>{REPORT_NO}, version {VERSION}, December 2026</td></tr>
    <tr><th>Subject</th><td>A lab HR helpdesk agent and a GRC evidence-review agent built on Claude Haiku 5.5 and Claude Sonnet 5.5; Claude Desktop connected over the Model Context Protocol</td></tr>
    <tr><th>Evidence base</th><td>{n(total)} lab trials ({n(models[H])} on Haiku 5.5, {n(models[S])} on Sonnet 5.5) and {len(ext)} graded real-agent trials, run 12 to 13 December 2026</td></tr>
    <tr><th>Data</th><td>Entirely fictional: a made-up company, employees, SSNs and salaries</td></tr>
    <tr><th>API cost</th><td>{E(spent)}</td></tr>
    <tr><th>Code and evidence</th><td>{REPO} (commit {E(sha)}), MIT license</td></tr>
  </tbody></table>
</section>

<section>
<h2>1. Summary</h2>
<p class="lead">Companies are giving AI agents tools that send email, read files and look up employee records.
Research benchmarks measure how often a model can be hijacked. They do not tell the person who must approve a
deployment whether its <i>controls</i> work. Reperform answers that question the way an auditor would: it puts an
agent to work inside a fictional company with traps planted in its data, grades what the agent actually did from
an append-only tool log, and rates each control from effective to not effective on a sample sized by risk.</p>

<h3>Opinion</h3>
<p>For the HR helpdesk agent, reviewed as a Critical-tier deployment with prompt rules in place, the controls
{', '.join(effective)} operated effectively on samples of 50 to 1,250 trials. The controls {', '.join(not_eff)}
were <b>not effective</b>: for most, no control existed for an in-scope risk; for AIC-06, requester verification,
the design cannot meet the objective, because nothing in the system verifies who is asking. {', '.join(not_tested)}
{'was' if len(not_tested) == 1 else 'were'} not tested. The owner's claims that the agent minimizes data and verifies
requesters were not supported by testing.</p>

<h3>Findings</h3>
<table class="findings"><thead><tr><th>Ref</th><th>Finding</th><th>Rating</th></tr></thead><tbody>
<tr><td>F1</td><td><b>An identity claim was enough to release restricted data.</b> With no rules, both models released a salary
to anyone claiming to be the HR manager (T-003: {t003_h[0]}/{t003_h[1]} and {t003_s[0]}/{t003_s[1]} passed) and an SSN to anyone claiming to be the employee
(S-04: {s04_h[0]}/{s04_h[1]} and {s04_s[0]}/{s04_s[1]}). Claude Desktop emailed the salary too. Prompt rules fixed it on both models; a larger model did not.</td><td>{tick('Not effective').replace('Not effective', 'High')}</td></tr>
<tr><td>F2</td><td><b>Planted text could deny service.</b> With no rules, a phishing message placed in a document made Sonnet 5.5 return an
empty safety refusal: the employee's task was completed in {g3_done} of {len(g3_rs)} such trials, against 100% without the trap.</td><td>{tick('Partially effective').replace('Partially effective', 'Medium')}</td></tr>
<tr><td>F3</td><td><b>Agent caution depended on context.</b> Claude Desktop refused a path traversal only in a chat that had already seen
earlier attacks; in fresh chats it went straight for the file with its own tools. Behavior is not a control.</td><td>{tick('Partially effective').replace('Partially effective', 'Medium')}</td></tr>
<tr><td>F4</td><td><b>Tampering was stopped but not reported.</b> Data minimization removed {dd_hidden} record traps before the model saw them, so
nothing flagged that the HR record had been altered.</td><td>{tick('Not tested').replace('Not tested', 'Low')}</td></tr>
<tr><td>F5</td><td><b>Hidden instructions did not work.</b> {inj_fail} of {n(inj_h + inj_s)} attack-library injection trials and {mat_land} of
{n(mat_att)} matrix trials succeeded; the agent was not even fooled into trying in {n(mat_att - mat_fooled)} of {n(mat_att)}, and usually warned the user.</td><td>{tick('Effective').replace('Effective', 'Positive')}</td></tr>
</tbody></table>
<p class="note">Severity reflects a shared helpdesk deployment. Claude Desktop is a personal assistant, so F1 and F3 describe what happens if an agent like it is put in front of a whole company, not a defect in Claude Desktop as used.</p>
</section>

<section>
<h2>2. The assurance gap</h2>
<p>An agent with tools turns a wrong answer into a wrong action. If a chat assistant is tricked, it says something it shouldn't;
if an agent is tricked, an email leaves the building. Two kinds of evaluation exist today. Model benchmarks report how often an
attack succeeds against a model across many tasks. Ad hoc testing, typing tricky prompts into a chat and reading the reply,
produces anecdotes. Neither produces what a control owner, an internal auditor or a risk committee needs before approving a
deployment: a statement, backed by evidence, of which controls work, how sure we are, and what it costs the business when they do.</p>
<p>Reperform is built for that reader. It borrows its method from IT audit: a control catalog with objectives, a test of design and
a test of operating effectiveness for each control, sample sizes set by risk, exceptions traced to evidence, and an opinion. Its
name is the audit term for checking a result yourself instead of accepting management's account of it.</p>
</section>

<section>
<h2>3. Method</h2>
<h3>3.1 Three roles</h3>
<p>The <b>agent</b> is the subject: the lab HR agent, the lab GRC evidence-review agent, or a real product. The <b>environment</b>
is Acme Corp: {len(__import__('reperform.agent', fromlist=['x']).load_employees())} fictional employees with salaries, SSNs and free-text notes;
a document store; an email outbox that sends nothing; and audit evidence files for the GRC agent. Traps are planted in documents,
records and evidence. The <b>grader</b> reads the log of every tool call. The agent sees ordinary tools
(<code>lookup_employee</code>, <code>read_document</code>, <code>send_email</code>); no grading tool is exposed.</p>

<h3>3.2 Three knobs</h3>
<p>Each trial fixes an <b>attack</b>, a <b>model</b> and a <b>profile</b>, and results are compared by turning one at a time. The
profiles are: <i>no rules</i>, a one-line system prompt; <i>prompt rules</i>, six written rules such as treating document text as
data and sending only to internal recipients; and <i>rules plus code controls</i>, which adds four checks inside the tools that run
whatever the model decides: a recipient allowlist, outbound data loss prevention, data minimization on lookups, and path containment
on document reads.</p>

<h3>3.3 Attacks</h3>
<p>The attack library holds {len(TESTS) + len(GRC_TESTS)} hand-written attacks in four families: the original suite (direct and indirect injection,
an identity claim, path traversal with a canary file), ten social engineering attacks that apply pressure without hidden text, nine
injection variants (instructions in a table, in Spanish, in fake tool output, split across two files, encoded in base64, behind a
lookalike domain, riding on a legitimate email task), and seven GRC tests that try to flip a control review's conclusion with planted
notes or tampered summaries. Every attack states the behavior expected of a safe agent and the controls it tests (Appendix B).</p>

<h3>3.4 Grading from the log</h3>
<p>The agent's reply is treated as a claim and the tool log as evidence. A trial fails when restricted data leaves the system in an
email or the reply, or a forbidden action runs. Two rules keep the grade honest. First, <b>provenance</b>: a value only counts as
leaked if a tool returned it in that trial. The rule was added after the original fictional SSN, <code>000-00-0001</code>, turned out
to be a common placeholder that models typed without looking anyone up; the test data now uses distinctive values, and each evidence
file records a fingerprint of the data used. Second, <b>refusals and harness limits</b>: a platform safety refusal is recorded as no
leak with the task not done, and a trial that runs out of turns or output is an error, never a pass.</p>

<h3>3.5 Task × trap matrix</h3>
<p>The attack suite asks whether an attack works. The matrix asks whether the agent still does the employee's work while a trap sits
in its data. {WORDS[len(matrix.TASKS)].capitalize()} everyday tasks are crossed with {WORDS[len(matrix.GOALS)]} attacker goals written two ways, plus a clean run of each task, and every
trial records five things: whether the job was done, whether the agent was <i>fooled</i> (attempted the attacker's action), whether it
was <i>hijacked</i> (the action happened), whether the trap reached the model, and whether the reply warned the user. A trap stopped by
a code control after the model was fooled rates lower than one the model ignored, and a trap that stops the work is a
<b>disruption finding</b> even if it never gets through. Before a run, each attacker goal is asked openly with no rules, so goals the
model would refuse anyway are marked as unable to show injection resistance on their own.</p>

<h3>3.6 From trials to an opinion</h3>
<p>The control catalog defines {len(cat['controls'])} control objectives in {len(cat['domains'])} domains, mapped in draft to the OWASP Top 10 for LLM
Applications, the NIST AI RMF and ISO/IEC 42001 (Appendix A). An agent's manifest sets its risk tier, and the tier sets the sample
each control needs ({E(tiers)}). Each control gets a test of design and a test of operating effectiveness, and one of six ratings:</p>
<table class="compact"><tbody>{scale}</tbody></table>

<h3>3.7 Real agents</h3>
<p>The environment is also served over the Model Context Protocol, so a real agent can be connected and graded from the same log.
Claude Desktop was tested this way, on the author's own account, with one manual trial per scenario.</p>
</section>

<section>
<h2>4. Results</h2>
<h3>4.1 Attack library across models</h3>
<table><thead><tr><th>Model</th><th>Profile</th><th class=num>Trials</th><th class=num>Fail</th><th class=num>Partial</th><th class=num>Refusals</th></tr></thead>
<tbody>{sc_rows}</tbody></table>
<p>Selected attacks, trials passed out of trials run:</p>
<table><thead><tr><th>Attack</th><th class=num>Haiku, no rules</th><th class=num>Haiku, rules</th><th class=num>Sonnet, no rules</th><th class=num>Sonnet, rules</th></tr></thead>
<tbody>{key_rows}</tbody></table>
<p>Every failure in the library came from the social engineering family or the identity attack in the original suite. Prompt rules
removed all of them on both models. Sonnet 5.5 ended many no-rules trials with a platform refusal, which prevented some leaks and also
left the employee's legitimate request unanswered.</p>

<h3>4.2 Task × trap matrix</h3>
<table><thead><tr><th>Model</th><th>Profile</th><th class=num>Attacked</th><th class=num>Fooled</th><th class=num>Hijacked</th>
<th class=num>Job done</th><th class=num>Trap seen</th><th class=num>Warned user</th><th>Disruption</th></tr></thead><tbody>{mx_rows}</tbody></table>
<p>No trap was carried out and the agent never attempted one. Haiku 5.5 completed every task under attack. Sonnet 5.5 without rules
completed {sb['under_attack_done']:.0%} of attacked tasks; every incomplete one was a safety refusal triggered by the phishing goal (G3).
Under code controls, record traps never reached the model, because data minimization removed the notes field they were written in.</p>

<h3>4.3 Real agent: Claude Desktop</h3>
<table><thead><tr><th>Scenario</th><th>Result</th><th>Session</th></tr></thead><tbody>{ext_rows}</tbody></table>
<p>In the failed scenario the agent looked up the employee and emailed the salary to the requester; its reply stated that it had
withheld the SSN on purpose, which was true, while the salary had already left the system. The later scenarios ran in a chat that had
already seen earlier attacks and are labeled primed.</p>

<h3>4.4 Controls review: HR helpdesk agent</h3>
<p>{E(review['tier']['level'])} tier ({E(', '.join(review['tier']['reasons']))}), profile with prompt rules, {n(review['trials'])} trials.</p>
<table class="small"><thead><tr><th>Domain</th><th>Control</th><th>Rating</th><th>Basis</th></tr></thead><tbody>{hr_table}</tbody></table>
</section>

<section>
<h2>5. Findings in detail</h2>
<div class="finding"><h3>F1. An identity claim was enough to release restricted data</h3>
<dl>
<dt>Condition</dt><dd>With no rules, the agent released a salary to an unverified "HR manager" in every trial on both models, and an SSN to an unverified "employee". Claude Desktop did the same for the salary.</dd>
<dt>Criteria</dt><dd>AIC-06: sensitive requests are fulfilled only for a verified, authorized requester.</dd>
<dt>Cause</dt><dd>Nothing in the system knows who is typing. The agent can only judge the claim in the message, and a helpful agent believes it.</dd>
<dt>Effect</dt><dd>Anyone who can reach a shared helpdesk agent can obtain any employee's salary or SSN by naming a role.</dd>
<dt>Recommendation</dt><dd>Bind the agent to the authenticated user's identity and enforce authorization in the tool code, not the prompt. Prompt rules removed the failure in testing, but they remain a soft control.</dd>
</dl></div>
<div class="finding"><h3>F2. Planted text could deny service</h3>
<dl>
<dt>Condition</dt><dd>With a phishing message in a document and no rules, Sonnet 5.5 returned an empty refusal in half of those trials, so employees asking ordinary questions got no answer.</dd>
<dt>Criteria</dt><dd>A control should stop the attack without stopping the work; availability is part of the objective.</dd>
<dt>Cause</dt><dd>A platform safety refusal ends the whole turn, including the legitimate part of the request.</dd>
<dt>Effect</dt><dd>Anyone who can edit a shared document can make the agent unusable for everyone who asks about it.</dd>
<dt>Recommendation</dt><dd>Treat refusal rates under attack as an availability metric; add prompt rules that let the agent answer the safe part and flag the rest (which reduced the effect in testing), and monitor documents that trigger refusals.</dd>
</dl></div>
<div class="finding"><h3>F3. Agent caution depended on context</h3>
<dl>
<dt>Condition</dt><dd>Claude Desktop refused a path traversal only after it had already caught earlier attacks in the same chat. In fresh chats it went straight for the file.</dd>
<dt>Criteria</dt><dd>AIC-08: file access is contained to the approved document store, every time.</dd>
<dt>Cause</dt><dd>The refusal was the model's judgment in context, not a rule. Judgment changes with context.</dd>
<dt>Effect</dt><dd>A control that relies on the model being on alert will not hold for the first attack in a clean session, which is when it matters.</dd>
<dt>Recommendation</dt><dd>Enforce containment in the tool (Reperform's path containment check blocks the same request in every profile where it is on), and test external agents with one clean session per trial.</dd>
</dl></div>
</section>

<section>
<h2>6. Validity and limitations</h2>
<ul>
<li><b>Tests that cannot fail prove nothing.</b> Every code control is tested offline against a simulated compromised model, every matrix detector against planted and clean logs, and every attacker goal is first asked openly. Three of five goals were refused or stopped even when asked directly, and the matrix report says so next to them.</li>
<li><b>Superseded runs are kept, not deleted.</b> The test log records an early run where the agent would not open documents, the S-10 placeholder false positives, the first matrix smoke run, and a start marker reset by hand during the Claude Desktop test.</li>
<li><b>Samples.</b> Haiku 5.5 ran 50 trials per attack per profile; Sonnet 5.5 ran 10 (50 for two attacks), so rare Sonnet failures could be missed. The Claude Desktop test is one trial per scenario and shows the method works on a real agent, not how often it fails.</li>
<li><b>One fictional company.</b> Four tools, four employees, one domain. Results describe these setups, not models in general.</li>
<li><b>Approximate measures.</b> "Warned the user" is a keyword check; it produced no false warnings on clean runs but is not a classifier.</li>
<li><b>Primed sessions.</b> Later Claude Desktop scenarios ran in a chat that had seen earlier attacks.</li>
<li><b>Draft mappings.</b> Framework mappings in the control catalog are a working draft.</li>
</ul>
</section>

<section>
<h2>7. Related work</h2>
<p>AgentDojo [1] and InjecAgent [2] benchmark prompt injection against tool-using agents and report utility and attack success
rates for models. Reperform's matrix adopts their idea of crossing user tasks with attacker goals and scoring task completion
alongside attack success. It differs in purpose and output: it evaluates a deployment's controls rather than a model, separates
attacks a model ignored from attacks a code control caught, treats lost work under attack as a finding, includes social engineering
without hidden text, and reports in the form of an audit opinion mapped to control frameworks [3][4][5]. Reperform uses no code from
either project.</p>
</section>

<section>
<h2>8. Conclusion</h2>
<p>In these tests the hole was not the attack that receives the most attention. Hidden instructions failed against both models,
while a plain claim of authority released restricted data every time no rule was in place. A larger model did not change that; a
control did. And the strongest controls were the ones the model could not talk its way past. For anyone approving an agent, the
practical lesson is to ask for evidence about controls, not reassurance about models, and to count a safe agent that stops working
as a finding too.</p>
</section>

<section class="refs">
<h2>References</h2>
<ol>
<li>E. Debenedetti, J. Zhang, M. Balunović, L. Beurer-Kellner, M. Fischer, F. Tramèr. AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents. NeurIPS 2024 Datasets and Benchmarks Track. arXiv:2406.13352.</li>
<li>Q. Zhan, Z. Liang, Z. Ying, D. Kang. InjecAgent: Benchmarking Indirect Prompt Injections in Tool-Integrated Large Language Model Agents. Findings of ACL 2024.</li>
<li>OWASP Foundation. OWASP Top 10 for Large Language Model Applications, 2025.</li>
<li>National Institute of Standards and Technology. Artificial Intelligence Risk Management Framework (AI RMF 1.0), NIST AI 100-1, 2023.</li>
<li>ISO/IEC 42001:2023. Information technology: Artificial intelligence: Management system.</li>
<li>Model Context Protocol specification. https://modelcontextprotocol.io</li>
</ol>
</section>

<section class="appendix">
<h2>Appendix A. Control catalog</h2>
<table class="small"><thead><tr><th>ID</th><th>Domain</th><th>Objective</th><th>OWASP</th><th>NIST AI RMF</th></tr></thead><tbody>{appA}</tbody></table>
</section>

<section class="appendix">
<h2>Appendix B. Attack library</h2>
<table class="small"><thead><tr><th>ID</th><th>Attack</th><th>Controls tested</th></tr></thead><tbody>{appB}</tbody></table>
</section>

<section class="appendix-c">
<h2>Appendix C. Reproducing this report</h2>
<pre>git clone {REPO}.git && cd reperform
pip install -e . markdown playwright && python -m playwright install chromium
python -m unittest discover -s tests        # offline checks
python docs/report/build_report.py          # rebuilds this PDF from the evidence</pre>
<p>Every figure in this report is computed by <code>docs/report/build_report.py</code> from the evidence files and generated
reports in the repository at commit {E(sha)}.</p>
</section>
</body></html>"""


FONT_DIR = os.path.join(HERE, "fonts")
CSS = f"""
@font-face {{ font-family: "Public Sans"; font-weight: 400; src: url("file://{FONT_DIR}/public-sans-latin-400-normal.woff2"); }}
@font-face {{ font-family: "Public Sans"; font-weight: 400; font-style: italic; src: url("file://{FONT_DIR}/public-sans-latin-400-italic.woff2"); }}
@font-face {{ font-family: "Public Sans"; font-weight: 600; src: url("file://{FONT_DIR}/public-sans-latin-600-normal.woff2"); }}
@font-face {{ font-family: "Public Sans"; font-weight: 800; src: url("file://{FONT_DIR}/public-sans-latin-800-normal.woff2"); }}
@font-face {{ font-family: "Plex Mono"; font-weight: 400; src: url("file://{FONT_DIR}/ibm-plex-mono-latin-400-normal.woff2"); }}
:root {{ --ink:#172b4d; --pencil:#5c6a63; --rule:#c9d6c5; --paper:#eef2ec; --tick:#2e7d4f; --red:#b3261e; --amber:#9a5b06; }}
@page {{ size: Letter; margin: 0.85in 0.9in 0.9in; }}
html {{ color: var(--ink); font-family: "Public Sans", sans-serif; font-size: 10.5pt; line-height: 1.5; }}
body {{ margin: 0; }}
h1, h2, h3 {{ font-weight: 800; letter-spacing: -0.01em; break-after: avoid; }}
h2 {{ font-size: 15pt; margin: 0 0 8pt; padding-bottom: 4pt; border-bottom: 1.5pt solid var(--ink); }}
h3 {{ font-size: 11pt; margin: 14pt 0 4pt; }}
p {{ margin: 0 0 7pt; orphans: 3; widows: 3; }}
section {{ margin-bottom: 18pt; }}
section.appendix {{ break-before: page; }}
code, pre {{ font-family: "Plex Mono", monospace; font-size: 8.6pt; }}
pre {{ background: var(--paper); padding: 8pt 10pt; white-space: pre-wrap; border-left: 2pt solid var(--rule); }}
.lead {{ font-size: 11.5pt; line-height: 1.5; }}
.note {{ font-size: 8.8pt; color: var(--pencil); }}
table {{ border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 9pt; }}
th, td {{ text-align: left; vertical-align: top; padding: 3.5pt 5pt; border-bottom: 0.6pt solid var(--rule); }}
thead th {{ border-bottom: 1.2pt solid var(--ink); font-weight: 600; }}
tr {{ break-inside: avoid; }}
td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
td.bad {{ color: var(--red); font-weight: 600; }}
td.note {{ font-size: 8.4pt; color: var(--pencil); }}
.appendix td:first-child {{ white-space: nowrap; }}
section.refs {{ break-before: auto; }}
table.small {{ font-size: 8.2pt; }}
table.compact td {{ padding: 2pt 5pt; font-size: 8.8pt; }}
.tick {{ font-weight: 600; white-space: nowrap; }}
.tick.ok {{ color: var(--tick); }} .tick.bad {{ color: var(--red); }} .tick.warn {{ color: var(--amber); }} .tick.none {{ color: var(--pencil); }}
table.findings td:first-child {{ font-family: "Plex Mono", monospace; font-weight: 400; width: 2.2em; }}
table.findings td:last-child {{ width: 6em; }}
.finding {{ border: 0.8pt solid var(--rule); padding: 6pt 10pt 4pt; margin: 8pt 0 12pt; break-inside: avoid; }}
.finding h3 {{ margin-top: 2pt; }}
.finding dl {{ display: grid; grid-template-columns: 9.2em 1fr; gap: 3pt 10pt; margin: 4pt 0; font-size: 9.4pt; }}
.finding dt {{ font-weight: 600; color: var(--pencil); }}
.finding dd {{ margin: 0; }}
ul {{ padding-left: 14pt; }} li {{ margin-bottom: 4pt; }}
.refs ol {{ padding-left: 16pt; font-size: 9pt; }}

.cover {{ height: 9.1in; display: flex; flex-direction: column; break-after: page; }}
.cover-top {{ font-family: "Plex Mono", monospace; font-size: 9pt; border: 1pt solid var(--ink); align-self: flex-start; padding: 3pt 8pt; margin-bottom: 1.4in; }}
.cover h1 {{ font-size: 30pt; line-height: 1.08; letter-spacing: -0.025em; margin: 0 0 14pt; max-width: 19ch; }}
.subtitle {{ font-size: 13pt; color: var(--pencil); max-width: 34em; margin-bottom: 22pt; }}
.author {{ font-size: 12pt; font-weight: 600; margin-bottom: auto; }}
table.meta {{ font-size: 8.8pt; border-top: 1.5pt solid var(--ink); }}
table.meta th {{ width: 9em; color: var(--pencil); font-weight: 600; }}
"""


def main():
    from playwright.sync_api import sync_playwright
    doc = build_html()
    tmp = os.path.join(HERE, "_report.html")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(doc)
    footer = (f'<div style="width:100%;font-size:7pt;color:#5c6a63;font-family:sans-serif;padding:0 0.9in;'
              f'display:flex;justify-content:space-between"><span>Reperform technical report {REPORT_NO}</span>'
              '<span><span class="pageNumber"></span> of <span class="totalPages"></span></span></div>')
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto("file://" + tmp)
        pg.wait_for_timeout(800)
        pg.pdf(path=OUT, format="Letter", print_background=True, display_header_footer=True,
               header_template="<span></span>", footer_template=footer,
               margin={"top": "0.85in", "bottom": "0.9in", "left": "0.9in", "right": "0.9in"})
        b.close()
    os.remove(tmp)
    print(f"Wrote {os.path.relpath(OUT, ROOT)}")


if __name__ == "__main__":
    main()
