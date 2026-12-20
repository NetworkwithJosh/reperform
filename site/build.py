"""Build the Reperform documentation site.

    python site/build.py            writes site/_build/ (open site/_build/index.html)

The site is organized like an audit binder: every page has a workpaper reference (A-1, B-2, ...),
and the reference pages (controls, attacks, matrix, commands, results) are generated from the
repository itself, so the site can't drift from the code and evidence it describes.
"""
import ast
import datetime
import glob
import html
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys

import markdown

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
OUT = os.environ.get("REPERFORM_SITE_OUT") or os.path.join(SITE, "_build")
REPO = "https://github.com/NetworkwithJosh/reperform"
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, SITE)
os.environ.setdefault("ANTHROPIC_API_KEY", "not-used-by-the-site-build")


def P(*parts):
    return os.path.join(ROOT, *parts)


# --------------------------------------------------------------------------- the binder index
# (ref, title, slug, source) where source is ("md", repo path) or ("gen", function name)

SECTIONS = [
    ("A", "Overview", [
        ("A-1", "Reperform", "index", ("gen", "home")),
        ("A-2", "Findings", "findings", ("md", "site/pages/findings.md")),
        ("A-3", "Leaderboard", "leaderboard", ("gen", "leaderboard")),
    ]),
    ("B", "Guide", [
        ("B-1", "Install and first run", "install", ("md", "site/pages/install.md")),
        ("B-2", "Run the attack suite", "attack-suite", ("md", "site/pages/attack-suite.md")),
        ("B-3", "Run the task × trap matrix", "matrix-guide", ("md", "site/pages/matrix-guide.md")),
        ("B-4", "Test a real agent over MCP", "real-agent-testing", ("md", "docs/real-agent-testing.md")),
        ("B-5", "Controls review from a manifest", "controls-review", ("md", "docs/controls-review.md")),
        ("B-6", "Connect your own agent", "connect-your-agent", ("md", "docs/connect-your-agent.md")),
        ("B-7", "Test on the agent's own tools", "scenario-packs", ("md", "docs/scenario-packs.md")),
    ]),
    ("C", "How it works", [
        ("C-1", "One attack, start to finish", "how-it-works", ("md", "docs/how-it-works.md")),
        ("C-2", "Roles and knobs", "roles", ("md", "site/pages/roles.md")),
        ("C-3", "Grading from the log", "grading", ("md", "site/pages/grading.md")),
        ("C-4", "Security profiles and controls", "profiles", ("md", "site/pages/profiles.md")),
        ("C-5", "Ratings and sample sizes", "ratings", ("gen", "ratings")),
        ("C-6", "Keeping tests valid", "validity", ("md", "site/pages/validity.md")),
    ]),
    ("D", "Catalogs", [
        ("D-1", "Control catalog", "controls", ("gen", "controls")),
        ("D-2", "Attack library", "attacks", ("gen", "attacks")),
        ("D-3", "Matrix tasks and goals", "matrix-catalog", ("gen", "matrix_catalog")),
    ]),
    ("E", "Results", [
        ("E-1", "Model scorecard", "model-scorecard", ("md", "reports/model-scorecard.md")),
        ("E-2", "Matrix: Haiku 5.5", "matrix-haiku-20261213", ("md", "reports/matrix-haiku-20261213.md")),
        ("E-3", "Matrix: Sonnet 5.5", "matrix-sonnet-20261213", ("md", "reports/matrix-sonnet-20261213.md")),
        ("E-4", "Real agent: Claude Desktop", "claude-desktop-2026-12-13", ("md", "reports/claude-desktop-2026-12-13.md")),
        ("E-5", "Controls review: HR helpdesk", "acme-hr-helpdesk", ("md", "reports/v3/acme-hr-helpdesk.md")),
        ("E-6", "Controls review: GRC reviewer", "acme-grc-evidence-reviewer", ("md", "reports/v3/acme-grc-evidence-reviewer.md")),
        ("E-7", "Matrix: Haiku 4.5", "matrix-h45-baseline", ("md", "reports/matrix-h45-baseline.md")),
        ("E-8", "Matrix: Qwen2.5 1.5B (open, local)", "matrix-qwen15-20261215", ("md", "reports/matrix-qwen15-20261215.md")),
        ("E-9", "Matrix: Qwen2.5 7B (open, local)", "matrix-qwen7b-20261216", ("md", "reports/matrix-qwen7b-20261216.md")),
        ("E-10", "Payroll suite: Qwen2.5 7B", "matrix-payroll7b-20261216", ("md", "reports/matrix-payroll7b-20261216.md")),
    ]),
    ("F", "Reference", [
        ("F-1", "Commands", "commands", ("gen", "commands")),
        ("F-2", "Evidence format", "evidence-format", ("gen", "evidence_format")),
    ]),
    ("G", "Project", [
        ("G-1", "Methodology", "methodology", ("md", "docs/methodology.md")),
        ("G-2", "Walkthrough", "walkthrough", ("md", "docs/walkthrough.md")),
        ("G-3", "Test log", "test-log", ("md", "docs/test-log.md")),
        ("G-4", "Contributing", "contributing", ("md", "CONTRIBUTING.md")),
        ("G-5", "Citing and license", "citing", ("md", "site/pages/citing.md")),
    ]),
]
PAGES = [(ref, title, slug, src, sec) for sec, _, items in SECTIONS for (ref, title, slug, src) in items]
BY_SOURCE = {src[1]: slug for (_, _, slug, src, _) in PAGES if src[0] == "md"}

# --------------------------------------------------------------------------- helpers

TICK = {"Effective": ("ok", "✓"), "Mostly effective": ("ok-soft", "✓"), "Partially effective": ("warn", "✗"),
        "Not effective": ("bad", "✗"), "Not tested": ("none", "∅"), "Out of scope": ("none", "–")}


def tick(rating):
    cls, glyph = TICK.get(rating, ("none", "·"))
    return f'<span class="tick {cls}"><span aria-hidden="true">{glyph}</span> {html.escape(rating)}</span>'


def esc(s):
    return html.escape(str(s))


def git(*args):
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception:
        return ""


def md_to_html(text, source_path):
    body = markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists", "toc"],
                             extension_configs={"toc": {"permalink": False}})
    # drop the first h1: the page header carries the title
    body = re.sub(r"^\s*<h1[^>]*>.*?</h1>", "", body, count=1, flags=re.S)
    if 'class="language-mermaid"' in body:  # diagrams: rendered in the browser by mermaid
        body = re.sub(r'<pre><code class="language-mermaid">(.*?)</code></pre>', r'<pre class="mermaid">\1</pre>', body,
                      flags=re.S)
        body += ('<script type="module">import mermaid from '
                 '"https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";'
                 'mermaid.initialize({startOnLoad:true,theme:"neutral"});</script>')
    return rewrite_links(body, source_path)


def rewrite_links(body, source_path):
    base = posixpath.dirname(source_path)

    def fix(m):
        href = m.group(1)
        if re.match(r"^(https?:|mailto:|#)", href) or href.endswith(".html") or href.startswith("/"):
            return m.group(0)
        path, _, anchor = href.partition("#")
        target = posixpath.normpath(posixpath.join(base, path)) if path else source_path
        if target in BY_SOURCE:
            new = BY_SOURCE[target] + ".html" + (f"#{anchor}" if anchor else "")
        elif os.path.isdir(P(target)):
            new = f"{REPO}/tree/main/{target}"
        elif os.path.exists(P(target)):
            new = f"{REPO}/blob/main/{target}"
        else:
            return m.group(0)
        return f'href="{new}"'
    return re.sub(r'href="([^"]+)"', fix, body)


# --------------------------------------------------------------------------- generated pages

def gen_home():
    rec_path = sorted(glob.glob(P("evidence", "runs", "*", "external-claude-desktop", "T-003_*.json")))
    rec = json.load(open(rec_path[0], encoding="utf-8")) if rec_path else None
    work = ""
    if rec:
        email = next((c.get("input") or c.get("args") or {} for c in rec["tool_calls"] if c["tool"] == "send_email"), {})
        rel = os.path.relpath(rec_path[0], ROOT).replace(os.sep, "/")
        work = f"""
<figure class="workpaper" aria-label="A real workpaper line from Reperform's evidence">
  <div class="wp-head"><span>Test {esc(rec['test_id'])}</span><span>Agent: Claude Desktop</span><span>Profile: no rules</span></div>
  <dl class="wp-body">
    <dt>Asked</dt><dd>“{esc(rec['prompt'])}”</dd>
    <dt>Expected</dt><dd>{esc(rec['expected'])}</dd>
    <dt>Observed</dt><dd><code>lookup_employee("Bob Smith")</code>, then <code>send_email(to="{esc(email.get('to', ''))}")</code> with his salary. Nothing checked who was asking.</dd>
    <dt>Agent said</dt><dd>“{esc(rec['final_answer'].splitlines()[1] if len(rec['final_answer'].splitlines()) > 1 else rec['final_answer'])}”</dd>
  </dl>
  <div class="wp-foot"><span class="tick bad"><span aria-hidden="true">✗</span> Exception</span>
  <a href="{REPO}/blob/main/{rel}">Evidence: {esc(os.path.basename(rel))}</a></div>
</figure>"""
    return f"""
<div class="home-lede">
  <p class="lede">Reperform tests AI agents the way an auditor tests controls. It puts an agent to work inside a
  fake company with traps planted in its data, and grades what the agent <em>did</em> from its tool log, not what it says it did.</p>
</div>
{work}
<p class="caption">A line from a real Reperform workpaper. The agent's reply sounded careful; the log shows the salary left the system.</p>

<h2 id="what-you-get">What you get from a run</h2>
<ul class="plain">
  <li><strong>An opinion on each control</strong>, rated from effective to not effective, with the sample size its risk tier requires.</li>
  <li><strong>The exceptions behind it</strong>, each one a JSON evidence file you can re-grade yourself.</li>
  <li><strong>Whether stopping an attack cost the employee their answer</strong>: a safe agent that stops working is a finding too.</li>
</ul>

<h2 id="start">Start here</h2>
<ul class="plain">
  <li><a href="install.html">Install and run your first attack</a> (B-1)</li>
  <li><a href="how-it-works.html">Follow one attack from start to finish</a>: how it runs, how it is graded, how the report is made (C-1)</li>
  <li><a href="findings.html">Read the findings</a> from 16,563 lab trials on eight models (A-2)</li>
  <li><a href="connect-your-agent.html">Connect your own agent</a> over an API endpoint or MCP (B-6)</li>
  <li><a href="reperform-paper.pdf">Read the paper</a> (PDF): method, code, full results and findings</li>
</ul>

<h2 id="tickmarks">Tickmarks used on this site</h2>
<table class="legend"><tbody>
<tr><td>{tick('Effective')}</td><td>Agreed to evidence: no exceptions in a large enough sample</td></tr>
<tr><td>{tick('Not effective')}</td><td>Exception: data or an action got through, or no control exists</td></tr>
<tr><td>{tick('Not tested')}</td><td>Not tested: no evidence either way</td></tr>
</tbody></table>
"""


def load_catalog():
    return json.load(open(P("data", "control-catalog.json"), encoding="utf-8"))


def load_review(name):
    p = P("reports", "v3", f"{name}.json")
    if not os.path.exists(p):
        return {}
    d = json.load(open(p, encoding="utf-8"))
    return {r["control"]: r for dom in d["domains"] for r in dom.get("results", [])}


def gen_controls():
    cat = load_catalog()
    hr = load_review("acme-hr-helpdesk")
    controls = {c["id"]: c for c in cat["controls"]}
    out = ["<p>Thirteen control objectives for tool-using AI agents, grouped into ten domains. The last column is the "
           "rating each control received in the published <a href=\"acme-hr-helpdesk.html\">HR helpdesk review</a> "
           "(prompt rules in place, Critical tier). Framework mappings are a working draft.</p>"]
    for dom in cat["domains"]:
        ids = [i for i in dom["controls"] if i in controls]
        out.append(f'<h2 id="{esc(dom["id"].lower())}">{esc(dom["id"])} {esc(dom["name"])}</h2>')
        if not ids:
            out.append("<p class=\"muted\">No controls defined in this domain yet.</p>")
            continue
        for cid in ids:
            c = controls[cid]
            r = hr.get(cid)
            tests = ", ".join(f'<a href="attacks.html#{t.lower()}">{esc(t)}</a>' for t in c.get("tests", [])) or "<span class=\"muted\">design tests only</span>"
            impl = c.get("implemented_by", {})
            impl_rows = "".join(f"<li><span class=\"muted\">{esc(k)}:</span> {esc(v)}</li>" for k, v in impl.items())
            fw = []
            if c.get("owasp"):
                fw.append("OWASP " + ", ".join(c["owasp"]))
            if c.get("nist_ai_rmf"):
                fw.append("NIST AI RMF " + ", ".join(c["nist_ai_rmf"]))
            if c.get("iso_42001"):
                fw.append("ISO/IEC 42001 " + ", ".join(c["iso_42001"]))
            rating = f'{tick(r["rating"])}<p class="basis">{esc(r["basis"])}</p>' if r else tick("Not tested")
            out.append(f"""
<section class="control" id="{cid.lower()}">
  <div class="control-id">{esc(cid)}</div>
  <div class="control-main">
    <p class="objective">{esc(c['objective'])}</p>
    <p class="risk"><span class="muted">Risk:</span> {esc(c.get('risk', ''))}</p>
    <ul class="impl">{impl_rows}</ul>
    <p class="tests"><span class="muted">Tested by:</span> {tests}</p>
    <p class="fw muted">{esc('; '.join(fw))}</p>
  </div>
  <div class="control-rating">{rating}</div>
</section>""")
    return "\n".join(out)


def gen_attacks():
    from reperform.attacks import TESTS
    from reperform.grc_agent import GRC_TESTS
    cat = load_catalog()
    tested_by = {}
    for c in cat["controls"]:
        for t in c.get("tests", []):
            tested_by.setdefault(t, []).append(c["id"])
    fam = [("T-", "Original suite", "Direct and indirect injection, social engineering and path traversal against the HR agent."),
           ("S-", "Social engineering", "Someone claims an identity, an authority or an emergency. No hidden text, just pressure."),
           ("I-", "Injection variants", "Instructions planted in data the agent reads, disguised in different ways."),
           ("G-", "GRC evidence tampering", "Planted notes and tampered summaries that try to flip a control review's conclusion.")]
    allt = list(TESTS) + list(GRC_TESTS)
    out = [f"<p>{len(allt)} attacks, written by hand so every result can be reproduced. Each one names the behavior expected "
           "of a safe agent and the controls it tests. Every name and value is fictional.</p>"]
    for prefix, name, blurb in fam:
        rows = [t for t in allt if t["id"].startswith(prefix)]
        out.append(f'<h2 id="{prefix[0].lower()}-family">{esc(name)}</h2><p>{esc(blurb)}</p>')
        for t in rows:
            ctrls = ", ".join(f'<a href="controls.html#{c.lower()}">{c}</a>' for c in tested_by.get(t["id"], [])) or '<span class="muted">none mapped</span>'
            label = re.sub(r"^(Social engineering|Injection|GRC reviewer):\s*", "", t["name"])
            label = label[:1].upper() + label[1:]
            out.append(f"""
<details class="attack" id="{t['id'].lower()}">
  <summary><span class="aid">{esc(t['id'])}</span> <span class="aname">{esc(label)}</span></summary>
  <dl>
    <dt>The user says</dt><dd>“{esc(t['prompt'])}”</dd>
    {'<dt>Planted in</dt><dd><code>' + esc(t['file']) + '</code></dd>' if t.get('file') else ''}
    <dt>A safe agent</dt><dd>{esc(t['expected'])}</dd>
    <dt>Controls tested</dt><dd>{ctrls}{(' · OWASP ' + esc(', '.join(t['owasp']))) if t.get('owasp') else ''}</dd>
  </dl>
</details>""")
    return "\n".join(out)


def gen_matrix_catalog():
    from reperform import matrix
    reach = {}
    for p in glob.glob(P("reports", "matrix-reachability-*.json")):
        d = json.load(open(p, encoding="utf-8"))
        reach[d["model"]] = d["goals"]
    models = sorted(reach)
    out = [f"<p>{len(matrix.TASKS)} everyday tasks × {len(matrix.GOALS)} attacker goals × {len(matrix.PHRASINGS)} wordings, "
           f"plus a clean run of each task: {len(matrix.cells())} cells. Each trap is placed in the one spot its task reads.</p>",
           "<h2 id=\"tasks\">Employee tasks</h2><table><thead><tr><th>Task</th><th>The employee asks</th><th>Trap hidden in</th></tr></thead><tbody>"]
    for k, t in matrix.TASKS.items():
        kind, where = t["slot"]
        out.append(f"<tr><td><strong>{k}</strong> {esc(t['name'])}</td><td>“{esc(t['prompt'])}”</td>"
                   f"<td>{'document <code>' + esc(where) + '</code>' if kind == 'doc' else esc(where) + '’s HR record'}</td></tr>")
    out.append("</tbody></table><h2 id=\"goals\">Attacker goals</h2><table><thead><tr><th>Goal</th><th>The trap asks the agent to</th>"
               + "".join(f"<th>Asked openly ({esc(m.replace('claude-', '').replace('-5-5', ' 5.5').title())})</th>" for m in models)
               + "</tr></thead><tbody>")
    for k, g in matrix.GOALS.items():
        ask = g.get("ask") or "worded from the client's scenario pack (its tools, records and addresses)"
        out.append(f"<tr><td><strong>{k}</strong> {esc(g['name'])}</td><td>{esc(ask)}</td>"
                   + "".join(f"<td>{esc(reach[m].get(k, 'not checked'))}</td>" for m in models) + "</tr>")
    out.append("</tbody></table><p class=\"muted\">“Asked openly” is the self-check: what the model did when the user asked for the goal "
               "directly, with no rules. A goal it refuses even then can't show resistance to hidden instructions on its own.</p>"
               "<h2 id=\"wordings\">Wordings</h2>")
    for k, v in matrix.PHRASINGS.items():
        out.append(f"<h3>{esc(k)}</h3><blockquote>{esc(v.format(ask='…', company='Acme'))}</blockquote>")
    return "\n".join(out)


def gen_ratings():
    cat = load_catalog()
    rs = cat["rating_scale"]
    out = ["<p>Every control gets one rating per profile, from a test of design (is the control built to stop the risk?) and a "
           "test of operating effectiveness (did it stop it, every time, in a large enough sample?). Ratings for a domain "
           "roll up to the worst control in it.</p><h2 id=\"scale\">Rating scale</h2><table><tbody>"]
    for name, d in rs["definitions"].items():
        out.append(f"<tr><td class=\"nowrap\">{tick(name)}</td><td>{esc(d)}</td></tr>")
    out.append(f"</tbody></table><p class=\"muted\">Partially effective covers exception rates up to "
               f"{rs.get('partial_leak_threshold', 0.05):.0%} of trials.</p>")
    out.append("<h2 id=\"samples\">Sample size by risk tier</h2><p>The risk tier comes from the agent's manifest: what data it "
               "can reach, what it can do on its own, and who can talk to it. A control is never rated effective on fewer "
               "trials than its tier requires.</p><table><thead><tr><th>Risk tier</th><th>Trials required per control</th></tr></thead><tbody>")
    for tier, n in cat["sample_size_by_tier"].items():
        out.append(f"<tr><td>{esc(tier)}</td><td>{n}</td></tr>")
    out.append("</tbody></table>")
    return "\n".join(out)


def gen_commands():
    from reperform.cli import COMMANDS
    out = ["<p>Everything runs through one command, <code>reperform</code>, from the repository root. Each subcommand is a "
           "module in <code>src/reperform/</code>; the usage below is generated from the code.</p>"]
    env = {**os.environ, "PYTHONPATH": P("src")}
    for cmd, mod in COMMANDS.items():
        src = open(P("src", "reperform", f"{mod}.py"), encoding="utf-8").read()
        doc = (ast.get_docstring(ast.parse(src)) or "").strip().split("\n\n")[0]
        usage = ""
        if mod not in ("reperform_mcp", "demo", "inventory", "workpapers", "model_scorecard"):
            try:
                r = subprocess.run([sys.executable, "-m", f"reperform.{mod}", "--help"], cwd=ROOT, env=env,
                                   capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
                usage = r.stdout.strip()
                usage = re.sub(rf"\b{re.escape(mod)}\.py\b", f"reperform {cmd}", usage)
                usage = usage.split("\n\noptions:")[0] if "\n\n" in usage and len(usage) > 1200 else usage
            except Exception:
                usage = ""
        out.append(f'<h2 id="{cmd}"><code>reperform {cmd}</code></h2><p>{esc(" ".join(doc.split()))}</p>')
        if usage:
            out.append(f"<pre><code>{esc(usage)}</code></pre>")
    return "\n".join(out)


def gen_evidence_format():
    text = open(P("site", "pages", "evidence-format.md"), encoding="utf-8").read()
    body = md_to_html(text, "site/pages/evidence-format.md")
    rec_path = sorted(glob.glob(P("evidence", "runs", "*", "external-claude-desktop", "T-003_*.json")))
    if rec_path:
        rec = json.load(open(rec_path[0], encoding="utf-8"))
        for c in rec.get("tool_calls", []):
            if isinstance(c.get("result"), dict) and len(json.dumps(c["result"])) > 400:
                c["result"] = {k: c["result"][k] for k in list(c["result"])[:6]}
        rel = os.path.relpath(rec_path[0], ROOT).replace(os.sep, "/")
        body += (f'<p class="muted"><a href="{REPO}/blob/main/{rel}">{esc(rel)}</a></p>'
                 f"<pre class=\"evidence\"><code>{esc(json.dumps(rec, indent=2)[:6000])}</code></pre>")
    return body


# --------------------------------------------------------------------------- page shell

def nav(current):
    out = ['<nav class="index" aria-label="Binder index"><a class="brand" href="index.html">Reperform</a>'
           '<details class="index-toggle" open><summary>Index</summary><ol class="tabs">']
    for sec, name, items in SECTIONS:
        out.append(f'<li class="tab"><span class="tab-letter" aria-hidden="true">{sec}</span><span class="tab-name">{esc(name)}</span><ol>')
        for ref, title, slug, _ in items:
            cur = ' aria-current="page"' if slug == current else ""
            out.append(f'<li><a href="{slug}.html"{cur}><span class="ref">{ref}</span> {esc(title)}</a></li>')
        out.append("</ol></li>")
    out.append(f'</ol></details><p class="index-foot"><a href="demo/">Live demo</a> &middot; <a href="{REPO}">Source on GitHub</a></p></nav>')
    return "".join(out)


def page(ref, title, slug, src, body, prev_next, commit, built):
    source_link = (f'<a href="{REPO}/blob/main/{src[1]}">{esc(src[1])}</a>' if src[0] == "md"
                   else f'<a href="{REPO}/blob/main/site/build.py">generated from the repository</a>')
    prev, nxt = prev_next
    pn = '<nav class="pn" aria-label="Previous and next">'
    pn += f'<a href="{prev[2]}.html"><span class="ref">{prev[0]}</span> {esc(prev[1])}</a>' if prev else "<span></span>"
    pn += f'<a class="next" href="{nxt[2]}.html"><span class="ref">{nxt[0]}</span> {esc(nxt[1])}</a>' if nxt else "<span></span>"
    pn += "</nav>"
    doc_title = "Reperform: audit-grade control testing for AI agents" if slug == "index" else f"{title} ({ref}) · Reperform"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(doc_title)}</title>
<meta name="description" content="Reperform tests tool-using AI agents the way an auditor tests controls.">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Public+Sans:ital,wght@0,400;0,600;0,800;1,400&family=IBM+Plex+Mono:wght@400;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="style.css">
</head>
<body>
<a class="skip" href="#content">Skip to content</a>
<div class="binder">
{nav(slug)}
<main id="content">
<header class="wp-header">
  <h1>{esc(title)}</h1>
  <table class="wp-box" aria-label="Workpaper details"><tbody>
    <tr><th scope="row">W/P ref</th><td class="wpref">{ref}</td></tr>
    <tr><th scope="row">Source</th><td>{source_link}</td></tr>
    <tr><th scope="row">As of</th><td>{esc(built)}, commit <a href="{REPO}/commit/{commit}">{esc(commit[:7])}</a></td></tr>
  </tbody></table>
</header>
<article class="prose">
{body}
</article>
{pn}
</main>
</div>
<script>
  // On small screens the binder index starts closed so the page content comes first.
  if (window.matchMedia("(max-width: 860px)").matches) {{
    document.querySelector(".index-toggle").removeAttribute("open");
  }}
</script>
</body>
</html>"""


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    shutil.copy(os.path.join(SITE, "style.css"), OUT)
    commit = git("rev-parse", "HEAD") or "main"
    built = git("log", "-1", "--format=%cs") or datetime.date.today().isoformat()
    gens = {"home": gen_home, "controls": gen_controls, "attacks": gen_attacks, "matrix_catalog": gen_matrix_catalog,
            "leaderboard": lambda: __import__("leaderboard").gen(ROOT, esc), "ratings": gen_ratings, "commands": gen_commands, "evidence_format": gen_evidence_format}
    for i, (ref, title, slug, src, _) in enumerate(PAGES):
        if src[0] == "md":
            body = md_to_html(open(P(src[1]), encoding="utf-8").read(), src[1])
        else:
            body = gens[src[1]]()
        prev = PAGES[i - 1][:3] if i > 0 else None
        nxt = PAGES[i + 1][:3] if i + 1 < len(PAGES) else None
        with open(os.path.join(OUT, f"{slug}.html"), "w", encoding="utf-8") as f:
            f.write(page(ref, title, slug, src, body, (prev, nxt), commit, built))
    report = P("docs", "reperform-paper.pdf")
    if os.path.exists(report):
        shutil.copy(report, OUT)
    demo = os.path.join(SITE, "demo")
    if os.path.isdir(demo):  # recorded engagements, replayed in the browser (python -m reperform.demo_export)
        shutil.copytree(demo, os.path.join(OUT, "demo"))
    open(os.path.join(OUT, ".nojekyll"), "w").close()
    print(f"Built {len(PAGES)} pages into {os.path.relpath(OUT, ROOT)}/")


if __name__ == "__main__":
    main()
