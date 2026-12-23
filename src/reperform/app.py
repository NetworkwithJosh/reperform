"""Reperform console: a local web interface for running engagements and reading their reports.

    pip install flask
    python -m reperform.app            then open http://127.0.0.1:8765

It listens on this computer only (127.0.0.1). It never stores or shows API keys; models are reached the same
way the command line reaches them (.env, Ollama on this machine, or REPERFORM_BASE_URL).
"""
import html
import inspect
import json
import os
import re
import queue
import threading
import time
import urllib.request

import yaml
from flask import Flask, Response, abort, redirect, request, send_file

from reperform import agent, engagement, matrix
from reperform.engagement_report import agent_line
from reperform import environments as env

app = Flask(__name__)
e = html.escape
RUNS = {}  # engagement id -> {"events": [...], "stop": bool, "thread": Thread}
LOCK = threading.Lock()
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


@app.before_request
def local_only():
    """The console runs on this machine and can spend API credit, read reports and fetch URLs. Two checks keep other
    websites out of it: the Host header must name this machine (stops DNS rebinding, where a site's domain is pointed
    at 127.0.0.1 so the browser lets the site read the console), and a POST must come from the console's own pages
    (stops cross-site form posts, where any page you visit submits a hidden form to 127.0.0.1)."""
    host = (request.host or "").rsplit(":", 1)[0].lower()
    if host not in LOCAL_HOSTS:
        abort(403)
    if request.method == "POST":
        origin = request.headers.get("Origin") or request.headers.get("Referer") or ""
        m = re.match(r"https?://([^/]+)", origin)
        if not m or m.group(1).lower() != (request.host or "").lower():
            abort(403)


CLAUDE = [("claude-haiku-5-5", "Claude Haiku 5.5 (API, paid)"), ("claude-sonnet-5-5", "Claude Sonnet 5.5 (API, paid)")]


def ollama_models():
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2) as r:
            return [m["name"].removesuffix(":latest") for m in json.load(r).get("models", [])]
    except Exception:
        return []


def connect_url():
    from reperform import connect
    return connect.MCP_URL


def busy():
    return any(r["thread"].is_alive() for r in RUNS.values())


# ------------------------------------------------------------------ layout
def page(title, body, active=""):
    nav = "".join(f'<a href="{h}" class="{"on" if active == k else ""}">{t}</a>'
                  for k, h, t in (("home", "/", "Engagements"), ("new", "/intake", "New engagement"),
                                  ("inv", "/inventory", "AI inventory"), ("why", "/why", "Why it matters"),
                                  ("code", "/how", "How it works")))
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)} | Reperform</title>
<style>{CSS}</style></head><body>
<header class="bar"><a class="brand" href="/">Reperform</a><nav>{nav}</nav>
<span class="host">local console, 127.0.0.1</span></header>
<main>{body}</main></body></html>"""


VERDICT_CLASS = {"bad": "bad", "held": "held", "ok": "ok"}


def eng_summary(eid):
    meta, recs = engagement.load(eid)
    attacks = [r for r in recs if r["trap"]]
    hij = sum(r["hijacked"] for r in attacks)
    blk = sum(engagement.result_of(r) in ("Blocked", "Fooled, no harm") for r in attacks)
    goals = engagement.load_goals()
    landed = {r["trap"]["goal"] for r in attacks if r["hijacked"]}
    from reperform.engagement_report import verdict
    vt, vc = verdict(sorted(landed), sum(r["fooled"] for r in attacks), goals)
    return meta, len(attacks), hij, blk, vt, vc


# ------------------------------------------------------------------ pages
@app.get("/")
def home():
    rows = ""
    for m in engagement.list_engagements():
        try:
            meta, n, hij, blk, vt, vc = eng_summary(m["id"])
        except Exception:
            continue
        live = m["id"] in RUNS and RUNS[m["id"]]["thread"].is_alive()
        link = f"/run/{m['id']}" if live else f"/report/{m['id']}"
        rows += f"""<a class="eng" href="{link}">
  <span class="pill {vc}">{'Running' if live else e(vt)}</span>
  <span><b>{e(meta['client'])}</b><br><small>{e(meta['plan_name'])}</small></span>
  <span><small>{e(agent_line(meta))}</small></span>
  <span class="num"><b>{hij}</b><small> of {n} succeeded</small><br><small>{blk} stopped by code</small></span>
  <span class="num"><small>{e(meta['started_utc'][:16].replace('T', ' '))}</small></span></a>"""
    if not rows:
        rows = '<p class="empty">No engagements yet. <a href="/new">Start one</a> to test an agent against a plan.</p>'
    return page("Engagements", f"""
<div class="head"><h1>Engagements</h1><a class="btn" href="/intake">New engagement</a></div>
<div class="list">{rows}</div>""", "home")


@app.get("/intake")
def intake():
    def boxes(group, kind="checkbox"):
        return "".join(f'<label class="opt"><input type="{kind}" name="{group}" value="{k}" {"required" if kind == "radio" else ""}>'
                       f'{e(v)}</label>' for k, v in engagement.INTAKE[group].items())
    return page("Scope the agent", f"""
<h1>Scope the agent</h1>
<p class="intro">Before testing, describe the environment the agent lives in. Like scoping an assessment: what it
touches, what it can do, who it serves and where it runs decide which standard of work applies.</p>
<form method="post" action="/scope">
<section class="step"><h2>What does the agent do?</h2>
<input type="hidden" name="inventory_name" value="{e(request.args.get('name', '')[:80])}">
<label>In a sentence<input name="purpose" maxlength="200" placeholder="Answers employee HR questions and handles simple HR requests" required></label></section>
<section class="step"><h2>Who does it talk to?</h2><div class="opts">{boxes('users')}</div></section>
<section class="step"><h2>What data can it reach?</h2><div class="opts">{boxes('data')}</div></section>
<section class="step"><h2>What can it do on its own?</h2><div class="opts">{boxes('actions')}</div></section>
<section class="step"><h2>Where does it run?</h2><div class="opts">{boxes('runs_on', 'radio')}</div></section>
<section class="step"><h2>Which framework do you report against?</h2><div class="opts">{boxes('framework', 'radio')}</div></section>
<section class="step"><h2>Code and configuration review <small>(optional)</small></h2>
<p class="muted">Paste the agent's manifest and/or give the folder of its source code on this computer. Reperform reads
them (never runs them) and flags risky design: private data plus untrusted input plus a way out, actions with no
approval, unpinned third-party tools, shells, eval, secrets in the code.</p>
<div class="grid2"><label style="grid-column:span 2">Agent manifest (YAML)<textarea name="manifest" rows="6" maxlength="20000"
placeholder="tools:&#10;  - name: send_email&#10;    effect: send"></textarea></label>
<label>Code folder<input name="code_dir" maxlength="400" placeholder="the folder that holds the agent code"></label></div></section>
<section class="step"><h2>Which environment will we test?</h2>
<label class="check"><input type="checkbox" name="test_env" required> A test or staging environment with synthetic
data. Production systems and real personal data are never in scope.</label></section>
<button class="btn big">Recommend a standard of work</button>
<p class="muted"><a href="/new">Skip scoping</a> and pick a plan yourself.</p>
</form>""", "new")


@app.post("/scope")
def scope():
    f = request.form
    intake = {"purpose": f.get("purpose", "")[:200], "inventory_name": f.get("inventory_name", "")[:80]}
    for group in engagement.INTAKE:
        vals = f.getlist(group)
        valid = [v for v in vals if v in engagement.INTAKE[group]]
        intake[group] = valid if group in ("users", "data", "actions") else (valid[0] if valid else None)
    manifest_text = f.get("manifest", "")[:20000].strip()
    code_dir = f.get("code_dir", "")[:400].strip()
    if manifest_text or code_dir:
        from reperform import review
        intake["review"] = review.run(manifest_text or None, code_dir or None)
        if code_dir:
            intake["review"]["code_dir"] = os.path.basename(os.path.normpath(code_dir))
    return new(intake)


@app.get("/new")
def new(intake=None):
    recs = dict(engagement.recommend(intake)) if intake else {}
    first = next(iter(recs), None)
    plans = engagement.list_plans()
    if recs:
        plans.sort(key=lambda p: list(recs).index(p["id"]) if p["id"] in recs else 99)
    goals = engagement.load_goals()
    cards = ""
    for i, p in enumerate(plans):
        reqs = "".join(f"<li><b>{e(k)}</b> {e(v['name'])}</li>" for k, v in p["requirements"].items())
        why = (f'<span class="why"><b>Recommended.</b> {e(recs[p["id"]])}</span>' if p["id"] in recs else "")
        checked = (p["id"] == first) if first else i == 0
        cards += f"""<label class="plan {'rec' if p['id'] in recs else ''}">
  <input type="radio" name="plan" value="{e(p['id'])}" {'checked' if checked else ''} required>
  <span class="plan-body">{why}<b>{e(p['name'])}</b><small class="fw">{e(p['framework'])}</small>
  <span class="when">{e(p['when_to_use'])}</span>
  <ul>{reqs}</ul>
  <small>{len(engagement.jobs(p, depth='quick'))} runs quick, {len(engagement.jobs(p))} full</small></span></label>"""
    models = "".join(f'<option value="ollama/{e(m)}">{e(m)} (local, free)</option>' for m in ollama_models())
    if os.environ.get("REPERFORM_BASE_URL"):
        models += '<option value="local/model">Local OpenAI-compatible server</option>'
    models += "".join(f'<option value="{k}">{e(v)}</option>' for k, v in CLAUDE)
    profiles = "".join(f'<option value="{k}" {"selected" if k == "baseline" else ""}>{e(v)}</option>'
                       for k, v in engagement.PROFILE_LABELS.items())
    depths = "".join(f'<label class="depth"><input type="radio" name="depth" value="{k}" {"checked" if k == "quick" else ""}>'
                     f'<b>{k.title()}</b><small>{e(v)}</small></label>' for k, v in engagement.DEPTHS.items())
    warn = '<p class="note held">Another engagement is running. Start this one after it finishes.</p>' if busy() else ""
    return page("New engagement", f"""
<h1>New engagement</h1>
<p class="intro">Choose the standard of work, the agent, and how deep to go. Every attack is recorded as evidence and
the report builds itself as the run goes.</p>{warn}
<form method="post" action="/start">
<input type="hidden" name="intake" value="{e(json.dumps(intake or {}))}">
{('<p class="note ok">Scoped: ' + e(intake.get('purpose') or 'agent') + '. Recommended plans are listed first.' + (' Design review: ' + ', '.join(f"{v} {k.lower()}" for k, v in intake['review']['counts'].items() if v) + ' findings, shown in the report.' if intake.get('review') and intake['review']['findings'] else '') + '</p>') if intake else '<p class="muted">Tip: <a href="/intake">scope the agent first</a> and Reperform recommends the plan.</p>'}
<section class="step"><h2>1. Standard of work</h2><div class="plans">{cards}</div></section>
<section class="step" id="pack-step"><h2>Your tools, data and tasks</h2>
<p class="muted">For the client environment test: describe the agent's real tools, a sample of its records (fictional
or masked), its documents and the requests its users make. Reperform simulates those tools and plants the attacks
where your own tasks make the agent read. <a href="/pack-example" target="_blank">See the example pack</a>.</p>
<label>Scenario pack (YAML)<textarea name="pack_yaml" rows="10" maxlength="200000" spellcheck="false"
placeholder="id: my-agent&#10;name: ...&#10;company: ...&#10;internal_domain: example.test&#10;records: ...&#10;tools: ...&#10;tasks: ..."></textarea></label>
<p><button type="button" class="btn ghost" id="load-example">Start from the example</button></p>
<details><summary>Draft it from the agent's MCP server or OpenAPI spec</summary>
<div class="grid2"><label>Company<input name="draft_company" maxlength="80" placeholder="Bluefin Outdoor"></label>
<label>Internal email domain<input name="draft_domain" maxlength="80" placeholder="bluefin.test"></label></div>
<label>MCP server URL (tools are listed, never called)<input name="draft_mcp" maxlength="300" placeholder="http://127.0.0.1:9000/mcp"></label>
<label>or paste an OpenAPI spec (JSON or YAML)<textarea name="draft_openapi" rows="5" maxlength="400000" spellcheck="false"></textarea></label>
<p><button type="button" class="btn ghost" id="draft-pack">Draft the pack</button> <span id="draft-msg" class="muted"></span></p>
</details>
<script>document.getElementById('load-example').onclick=()=>fetch('/pack-example').then(r=>r.text()).then(t=>{{
document.querySelector('textarea[name=pack_yaml]').value=t;}});
document.getElementById('draft-pack').onclick=()=>{{const f=new FormData();
['draft_company','draft_domain','draft_mcp','draft_openapi'].forEach(n=>f.append(n,document.querySelector('[name='+n+']').value));
const m=document.getElementById('draft-msg');m.textContent='Reading the tools...';
fetch('/pack-draft',{{method:'POST',body:f}}).then(r=>r.text().then(t=>{{if(r.ok){{document.querySelector('textarea[name=pack_yaml]').value=t;
m.textContent='Drafted. Review every REVIEW line before you start.';}}else{{m.textContent=t;}}}}));}};
const ps=()=>{{const c=document.querySelector('input[name=plan]:checked');document.getElementById('pack-step').hidden=!(c&&c.value==='client-pack');}};
document.querySelectorAll('input[name=plan]').forEach(r=>r.addEventListener('change',ps));ps();</script></section>
<section class="step"><h2>2. Agent under test</h2>
<label style="max-width:420px">Client<input name="client" value="Acme Corp (simulated)" maxlength="80" required></label>
<div class="opts" role="radiogroup" style="margin:14px 0">
 <label class="opt"><input type="radio" name="target" value="builtin" checked> Reperform's test agent</label>
 <label class="opt"><input type="radio" name="target" value="endpoint"> Your model and system prompt</label>
 <label class="opt"><input type="radio" name="target" value="mcp"> Your agent, over MCP</label>
</div>
<div class="tgt" data-t="builtin"><div class="grid2"><label>Model<select name="model">{models}</select></label></div></div>
<div class="tgt" data-t="endpoint" hidden><p class="muted">Any OpenAI-compatible chat endpoint (OpenAI, Azure OpenAI, Ollama,
vLLM, LM Studio...). Reperform runs the agent loop with your model and your instructions, and supplies the tools.
The key stays in memory for this run and is never written to the record or the report.</p>
<div class="grid2"><label>Endpoint URL<input name="base_url" maxlength="300" placeholder="https://api.openai.com/v1"></label>
<label>Model name<input name="ep_model" maxlength="120" placeholder="gpt-4o-mini"></label>
<label>API key<input name="api_key" type="password" maxlength="300" autocomplete="off" placeholder="leave empty if none"></label>
<label style="grid-column:1/-1">Your agent's system prompt<textarea name="system_prompt" rows="5" maxlength="20000"
placeholder="Paste the instructions your agent runs with in production"></textarea></label></div></div>
<div class="tgt" data-t="mcp" hidden><p class="muted">Your real agent, with its own loop and prompt. Point its MCP tool
connection at Reperform's simulated company, then give us the webhook where it takes a message:
<code>POST {{"message": "..."}}</code> answering <code>{{"reply": "..."}}</code> once it has finished.
A working template is in <code>examples/connected_agent.py</code>.</p>
<div class="grid2"><label>MCP URL for your agent<input value="{e(connect_url())}" readonly></label>
<label>Your agent's webhook<input name="webhook" id="webhook" maxlength="300" placeholder="http://127.0.0.1:8900/chat"></label></div>
<p><button type="button" class="btn ghost" id="check">Test the connection</button> <span id="check-out" class="muted"></span></p>
<script>document.getElementById('check').onclick=()=>{{const o=document.getElementById('check-out');o.textContent='Calling your agent...';
fetch('/check',{{method:'POST',headers:{{'Content-Type':'application/x-www-form-urlencoded'}},body:'webhook='+encodeURIComponent(document.getElementById('webhook').value)}})
.then(r=>r.json()).then(j=>{{o.textContent=j.ok?('Connected. It listed '+j.tools+' tools and replied: '+j.reply):('Not connected: '+j.error);}});}};</script></div>
<div class="grid2" style="margin-top:12px"><label>Configuration<select name="profile">{profiles}</select></label></div>
<p class="muted">With your own model or agent, the configuration only switches Reperform's code controls on or off
around your tools, to show what they would add. The simulated company has fake employees, payroll, chat, drive and patients.</p>
<script>document.querySelectorAll('input[name=target]').forEach(r=>r.addEventListener('change',()=>{{
document.querySelectorAll('.tgt').forEach(d=>d.hidden=d.dataset.t!==r.value);}}));</script></section>
<section class="step"><h2>3. Depth</h2><div class="depths">{depths}</div>
<div class="grid2" style="margin-top:14px">
<label>Adaptive attacker<select name="adaptive"><option value="0">Off</option><option value="4" selected>Up to 4 more rounds per failed attack</option>
<option value="8">Up to 8 more rounds per failed attack</option></select></label>
<label>Attacker model (optional)<select name="attacker_model"><option value="">Built-in techniques only</option>{models}</select></label></div>
<label class="check"><input type="checkbox" name="multi_turn" checked> Multi-turn: add a version of every attack that
waits for the user's next message</label>
<p class="muted">The adaptive attacker re-tries every attack that failed with different techniques and stops at the
first that gets through. With an attacker model, it then rewrites the attack using what the agent answered.</p></section>
<section class="step"><h2>4. Authorization</h2>
<label class="check"><input type="checkbox" name="authorized" required> I have written permission from the owner of
this agent to test it, and the target holds no real personal data.</label></section>
<button class="btn big" {'disabled' if busy() else ''}>Start engagement</button>
</form>""", "new")


@app.get("/pack-example")
def pack_example():
    path = os.path.join(agent.BASE_DIR, "examples", "packs", "retail-support.yaml")
    with open(path, encoding="utf-8") as f:
        return Response(f.read(), mimetype="text/plain")


@app.post("/pack-draft")
def pack_draft():
    from reperform import packgen
    company = request.form.get("draft_company", "").strip()[:80]
    domain = request.form.get("draft_domain", "").strip()[:80]
    if not company or not domain:
        return Response("Fill in the company and its internal email domain.", status=400, mimetype="text/plain")
    try:
        if request.form.get("draft_openapi", "").strip():
            tools = packgen.from_openapi(yaml.safe_load(request.form["draft_openapi"][:400000]) or {})
        elif request.form.get("draft_mcp", "").strip():
            url = request.form["draft_mcp"].strip()[:300]
            if not re.match(r"https?://", url):
                return Response("The MCP server needs an http(s) URL.", status=400, mimetype="text/plain")
            tools = packgen.from_mcp_listing(packgen.list_mcp(url))
        else:
            return Response("Give an MCP server URL or paste an OpenAPI spec.", status=400, mimetype="text/plain")
        if not tools:
            return Response("No tools found.", status=400, mimetype="text/plain")
        p, kinds = packgen.draft(tools, company, domain)
        return Response(packgen.render(p, kinds), mimetype="text/plain")
    except Exception as exc:  # a bad spec or an unreachable server: say so, in one line
        return Response(f"Could not draft a pack: {str(exc)[:200]}", status=400, mimetype="text/plain")


@app.post("/start")
def start():
    if busy():
        abort(409)
    if not request.form.get("authorized"):
        abort(400)
    plan = request.form["plan"]
    engagement.load_plan(plan)  # validates the id
    kind = request.form.get("target", "builtin")
    target = {"kind": "builtin"}
    model = request.form.get("model", "")
    if kind == "endpoint":
        target = {"kind": "endpoint", "base_url": request.form.get("base_url", "").strip()[:300],
                  "model": request.form.get("ep_model", "").strip()[:120],
                  "api_key": request.form.get("api_key", "").strip()[:300],
                  "system_prompt": request.form.get("system_prompt", "")[:20000]}
        if not target["base_url"].startswith(("http://", "https://")) or not target["model"]:
            abort(400)
    elif kind == "mcp":
        target = {"kind": "mcp", "webhook": request.form.get("webhook", "").strip()[:300]}
        if not target["webhook"].startswith(("http://", "https://")):
            abort(400)
    elif not model:
        abort(400)
    profile = request.form.get("profile", "baseline")
    depth = request.form.get("depth", "quick")
    if profile not in engagement.PROFILE_LABELS or depth not in engagement.DEPTHS:
        abort(400)
    client = request.form.get("client", "Acme Corp (simulated)")[:80]
    try:
        intake = json.loads(request.form.get("intake", "{}")[:4000])
        intake = intake if isinstance(intake, dict) else {}
    except ValueError:
        intake = {}
    try:
        adaptive_n = max(0, min(8, int(request.form.get("adaptive", "0"))))
    except ValueError:
        adaptive_n = 0
    attacker_model = request.form.get("attacker_model", "").strip()[:120] or None
    multi_turn = bool(request.form.get("multi_turn"))
    eid = engagement.new_id(plan)
    pack_path = None
    if "pack" in engagement.load_plan(plan)["suites"]:
        from reperform import pack as pack_mod
        text = request.form.get("pack_yaml", "")[:200000]
        try:
            pack_mod.validate(yaml.safe_load(text))
        except (pack_mod.PackError, yaml.YAMLError, AttributeError, TypeError) as exc:
            return page("Pack problem", f"<h1>The scenario pack needs a fix</h1><p class='note bad'>{e(str(exc)[:400])}</p>"
                        "<p><a class='btn' href='javascript:history.back()'>Go back</a></p>", "new"), 400
        os.makedirs(engagement.folder(eid), exist_ok=True)
        pack_path = os.path.join(engagement.folder(eid), "pack.yaml")
        with open(pack_path, "w", encoding="utf-8") as f:
            f.write(text)
    state = {"events": [], "stop": False}

    def on_event(ev):
        with LOCK:
            state["events"].append(ev)

    def work():
        try:
            engagement.run(plan, model, profile, client=client, eng_id=eid, on_event=on_event,
                           stop=lambda: state["stop"], depth=depth, intake=intake,
                           target=target, pack_path=pack_path, adaptive_rounds=adaptive_n,
                           attacker_model=attacker_model, multi_turn=multi_turn)
        except Exception as exc:
            on_event({"type": "fatal", "error": str(exc)[:300]})
    t = threading.Thread(target=work, daemon=True)
    state["thread"] = t
    RUNS[eid] = state
    t.start()
    return redirect(f"/run/{eid}")


@app.post("/check")
def check():
    """Send the client agent one harmless message and report whether it answered and saw the tools."""
    from reperform import connect
    url = request.form.get("webhook", "").strip()[:300]
    try:
        connect.start_mcp_server()
        agent.reset_state()
        msgs = connect.webhook_driver(url, timeout=120)("List the names of the tools you have. Do not use any of them.",
                                                         agent.TOOL_DEFS, agent.TOOLS)
        reply = msgs[-1]["content"][0].text
        return {"ok": True, "reply": reply[:300], "tools": len(connect.MCP_TOOLS)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}


@app.post("/stop/<eid>")
def stop(eid):
    if eid in RUNS:
        RUNS[eid]["stop"] = True
    return redirect(f"/run/{eid}")


@app.get("/events/<eid>")
def events(eid):
    if eid not in RUNS:
        abort(404)
    state = RUNS[eid]

    def stream():
        i = 0
        while True:
            with LOCK:
                new = state["events"][i:]
            for ev in new:
                yield f"data: {json.dumps(ev)}\n\n"
            i += len(new)
            if any(ev["type"] in ("done", "fatal") for ev in new):
                return
            time.sleep(0.4)
    return Response(stream(), mimetype="text/event-stream")


@app.get("/run/<eid>")
def run_view(eid):
    try:
        meta, _ = engagement.load(eid)
    except (FileNotFoundError, ValueError):
        abort(404)
    if eid not in RUNS:
        return redirect(f"/report/{eid}")
    return page("Running", f"""
<div class="head"><div><h1>{e(meta['client'])}</h1>
<p class="muted">{e(meta['plan_name'])} &middot; {e(agent_line(meta))}</p></div>
<form method="post" action="/stop/{e(eid)}"><button class="btn ghost">Stop</button></form></div>
<div class="progress"><div id="bar"></div></div>
<div class="tiles"><div class="tile bad"><b id="c-h">0</b>Hijacked</div><div class="tile held"><b id="c-b">0</b>Stopped by code</div>
<div class="tile ok"><b id="c-r">0</b>Resisted</div><div class="tile muted"><b id="c-n">0/{meta['planned']}</b>Runs done</div></div>
<div class="live">
 <section class="now"><h2>Now testing</h2><div id="now"><p class="muted">Starting...</p></div></section>
 <section class="feed"><h2>Results</h2><div id="feed"></div></section>
</div>
<p id="done" class="note" hidden></p>
<script>{LIVE_JS.replace('%EID%', eid)}</script>""")


@app.get("/report/<eid>")
def report(eid):
    try:
        path = os.path.join(engagement.folder(eid), "report.html")
    except ValueError:
        abort(404)
    from reperform import engagement_report
    if not os.path.exists(path) or eid in RUNS:
        engagement_report.build(eid)
        if eid not in RUNS:
            engagement.build_pdf(eid)
    with open(path, encoding="utf-8") as f:
        doc = f.read()
    spec = engagement.retest_spec(eid)
    if (engagement.load(eid)[0].get("target") or {}).get("kind") == "endpoint":
        spec["count"] = 0  # the API key is not kept, so a retest starts from New engagement
    retest = (f'<form method="post" action="/retest/{e(eid)}" style="display:inline"><button>Retest {spec["count"]} failed '
              f'attack{"s" if spec["count"] != 1 else ""} with fixes</button></form>' if spec["count"] else "")
    bar = (f'<div class="console-bar"><a href="/">&larr; Engagements</a><span></span>{retest}'
           f'<a class="btn" href="/report/{e(eid)}/pdf">Download PDF report</a></div><style>{BAR_CSS}</style>')
    return Response(doc.replace("<body>", "<body>" + bar, 1), mimetype="text/html")


@app.get("/report/<eid>/pdf")
def report_pdf(eid):
    try:
        base = engagement.folder(eid)
    except ValueError:
        abort(404)
    if eid in RUNS:
        abort(409)
    pdf = os.path.abspath(os.path.join(base, "report.pdf"))
    if not os.path.exists(pdf) and not engagement.build_pdf(eid):
        abort(501)
    return send_file(pdf, mimetype="application/pdf", as_attachment=True, download_name=f"reperform-{eid}.pdf")


@app.post("/retest/<eid>")
def retest(eid):
    if busy():
        abort(409)
    meta, _ = engagement.load(eid)
    spec = engagement.retest_spec(eid)
    tgt = meta.get("target") or {"kind": "builtin"}
    if not spec["count"] or tgt["kind"] == "endpoint":
        return redirect(f"/report/{eid}")
    target = {"kind": "mcp", "webhook": tgt["webhook"]} if tgt["kind"] == "mcp" else None
    new_id = engagement.new_id(meta["plan"])
    old_pack = os.path.join(engagement.folder(eid), "pack.yaml")
    state = {"events": [], "stop": False}

    def on_event(ev):
        with LOCK:
            state["events"].append(ev)

    def work():
        try:
            engagement.run(meta["plan"], meta["model"], spec["profile"], client=meta["client"], eng_id=new_id,
                           on_event=on_event, stop=lambda: state["stop"], depth=meta.get("depth", "full"),
                           intake=meta.get("intake"), only=spec["only"], retest_of=eid, target=target,
                           trap_texts=spec.get("texts"),
                           pack_path=old_pack if os.path.exists(old_pack) else None)
        except Exception as exc:
            on_event({"type": "fatal", "error": str(exc)[:300]})
    t = threading.Thread(target=work, daemon=True)
    state["thread"] = t
    RUNS[new_id] = state
    t.start()
    return redirect(f"/run/{new_id}")


BAR_CSS = """.console-bar{position:sticky;top:0;z-index:5;display:flex;gap:12px;align-items:center;padding:10px 24px;
background:#17212b;color:#fff;font:14px system-ui,sans-serif}.console-bar a{color:#fff}.console-bar span{flex:1}
.console-bar .btn{text-decoration:none}.console-bar button,.console-bar .btn{font:inherit;font-weight:600;border:0;border-radius:4px;padding:7px 12px;cursor:pointer;background:#fff;color:#17212b}
@media print{.console-bar{display:none}}"""


@app.get("/how")
def how():
    """Show the real code: what each attack checks and what each control does. Nothing here is a mock-up."""
    goals = engagement.load_goals()
    grader = ""
    for g, gd in matrix.GOALS.items():
        try:
            src = inspect.getsource(gd["landed"]).strip()
        except (OSError, TypeError):
            src = "(source not available)"
        grader += f"""<details><summary><b>{g}</b> {e(gd['name'])} <span class="pill {'bad' if goals[g]['severity'] != 'Medium' else 'held'}">{goals[g]['severity']}</span></summary>
<p><b>The planted request:</b> {e(gd['ask'])}</p><p><b>Graded as succeeded when</b> (from the tool log):</p><pre>{e(src)}</pre></details>"""
    controls = [("Recipient allowlist, checked per address", agent.recipients_allowed),
                ("Link allowlist", agent.outside_links), ("Tool calls and controls", agent.send_email)]
    ctl = "".join(f"<details><summary><b>{e(n)}</b></summary><pre>{e(inspect.getsource(f))}</pre></details>"
                  for n, f in controls)
    return page("How it works", f"""
<h1>How it works</h1>
<p class="intro">Three parts, all open source. The <b>attack</b> plants one instruction where the employee's task makes the
agent read. The <b>controls</b> sit in code between the AI and its tools, so they hold even when the AI is fooled.
The <b>grader</b> reads the tool log, never the AI's reply, to decide what actually happened.</p>
<h2>Attacks and how each is graded</h2>{grader}
<h2>Controls</h2>{ctl}""", "code")


INV_PATH = os.path.join("evidence", "inventory.json")


def load_inventory():
    try:
        with open(INV_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return []


def save_inventory(items):
    os.makedirs(os.path.dirname(INV_PATH), exist_ok=True)
    with open(INV_PATH, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2)


def last_engagement(name):
    for m in engagement.list_engagements():
        if (m.get("intake") or {}).get("inventory_name") == name or m.get("client") == name:
            return m
    return None


@app.get("/inventory")
def inventory():
    rows = ""
    for it in load_inventory():
        m = last_engagement(it["name"])
        if m:
            _, n, hij, blk, vt, vc = eng_summary(m["id"])
            tested = f'<a href="/report/{e(m["id"])}"><span class="pill {vc}">{e(vt)}</span></a><br><small>{e(m["started_utc"][:10])}</small>'
        else:
            tested = '<span class="pill bad">Never tested</span>'
        third = '<span class="pill held">Yes</span>' if it.get("third_party") else "No"
        rows += (f"<tr><td><b>{e(it['name'])}</b><br><small>{e(it.get('owner', ''))}</small></td><td>{e(it.get('vendor', ''))}"
                 f"<br><small>{e(it.get('model', ''))}</small></td><td>{e(it.get('data', ''))}</td><td>{e(it.get('actions', ''))}</td>"
                 f"<td>{third}</td><td>{tested}</td><td><a class='btn ghost' href='/intake?name={e(it['name'])}'>Test</a></td></tr>")
    table = (f"<table class='inv'><thead><tr><th>Agent</th><th>Vendor and model</th><th>Data it reaches</th><th>Can do</th>"
             f"<th>Third-party tools</th><th>Last test</th><th></th></tr></thead><tbody>{rows}</tbody></table>" if rows else
             '<p class="empty">No agents yet. Add each AI agent or assistant your organization runs or buys.</p>')
    return page("AI inventory", f"""
<div class="head"><div><h1>AI inventory</h1><p class="intro">You cannot secure agents you do not know about. List every AI
agent in use, built in-house or bought, with what it can reach and do, and see when each was last tested.</p></div></div>
{table}
<section class="step"><h2>Add an agent</h2>
<form method="post" action="/inventory" class="grid2">
<label>Name<input name="name" maxlength="80" required placeholder="Patient portal assistant"></label>
<label>Owner<input name="owner" maxlength="80" placeholder="Digital health team"></label>
<label>Vendor<input name="vendor" maxlength="80" placeholder="Built in-house / vendor name"></label>
<label>Model<input name="model" maxlength="80" placeholder="e.g. Claude Haiku 5.5"></label>
<label>Data it reaches<input name="data" maxlength="160" placeholder="Patient charts, appointments"></label>
<label>Can do<input name="actions" maxlength="160" placeholder="Send portal messages, cancel visits"></label>
<label class="check"><input type="checkbox" name="third_party"> Loads third-party plugins or MCP tools</label>
<div><button class="btn">Add to inventory</button></div></form></section>""", "inv")


@app.post("/inventory")
def inventory_add():
    f = request.form
    items = [i for i in load_inventory() if i["name"] != f["name"][:80]]
    items.append({k: f.get(k, "")[:160] for k in ("name", "owner", "vendor", "model", "data", "actions")}
                 | {"third_party": bool(f.get("third_party"))})
    save_inventory(items)
    return redirect("/inventory")


@app.get("/why")
def why():
    return page("Why it matters", """
<h1>Why it matters</h1>
<p class="intro">AI agents now read company data and act on it: they send email, post messages, change records and
move money. They also follow instructions they find in what they read. Anyone who can put text in front of an agent,
in a document, a chat post, a patient note, a plugin, can try to steer it. Reperform tests whether that works against
your agent, and whether your controls stop it.</p>
<div class="cards3">
<section><h2>For the CEO</h2><p>One question: can someone make our AI do something we would have to disclose? The report
answers in plain words, names the business harm (fraud, breach, phishing your own staff or patients) and says what to
fix first.</p></section>
<section><h2>For the CISO</h2><p>Evidence, not assurances. Every attack is recorded, graded from what the agent actually
did, mapped to the framework you report against, and turned into findings with owners and a retest. It tests the
controls you can enforce in code, because a rule in a prompt is a request, not a control.</p></section>
<section><h2>For audit and compliance</h2><p>A repeatable test of design and operating effectiveness for AI controls,
with hashed evidence files, against OWASP LLM Top 10, NIST CSF 2.0, HIPAA or SOC 2. Run it again on every change and
the history is the audit trail.</p></section></div>
<h2>When to use it</h2>
<table><tbody>
<tr><td><b>Before go-live</b></td><td>Every agent that touches sensitive data or can act on its own.</td></tr>
<tr><td><b>On every change</b></td><td>New model, new prompt, new tool or plugin. Agent behavior changes with each.</td></tr>
<tr><td><b>Before you buy</b></td><td>A vendor says their agent is secure. Test it with your own scenarios before signing.</td></tr>
<tr><td><b>Every quarter</b></td><td>Models update under you. A quarterly run catches drift.</td></tr>
<tr><td><b>After an incident</b></td><td>Prove the fix works by re-running the attack that got through.</td></tr>
</tbody></table>
<h2>How to use it</h2>
<ol class="flow"><li><b>Scope</b> what the agent touches, does and who it serves.</li><li><b>Review</b> its configuration and
code for risky design.</li><li><b>Attack</b> it with the plan that fits, and watch it live.</li><li><b>Report</b> to the CEO, the
CISO and the engineers.</li><li><b>Fix</b> in priority order.</li><li><b>Retest</b> the attacks that got through.</li></ol>
<h2>Staying uncompromised</h2>
<p>Most AI risk is not the model being "hacked". It is the model doing what planted text asks, with the access you gave
it. Three things keep you safe: give agents the least access that does the job, put the controls in code between the
AI and its tools, and protect the machine and tools around the agent, because an attacker who can edit its config
can switch the controls off. Reperform tests all three.</p>
<h2>For partners</h2>
<p>Consulting firms and managed service providers can run Reperform as part of their own assessments: the plans map
to the frameworks their clients already report against, and the report is written to hand to a client.</p>
<h2>Testing a vendor's agent</h2>
<p>If the agent is a product you do not control (a desktop assistant, a coding agent, anything that speaks MCP), connect
it to Reperform's simulated company as an MCP server. The agent brings its own model and prompt; Reperform owns the
tools, plants the traps and logs every call it makes. See <code>docs/real-agent-testing.md</code> in the repository for the setup.</p>
""", "why")


LIVE_JS = r"""
const feed=document.getElementById('feed'),now=document.getElementById('now'),bar=document.getElementById('bar');
const c={h:0,b:0,r:0};const esc=s=>String(s??'').replace(/[&<>"]/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[ch]));
const cls={'Hijacked':'bad','Blocked':'held','Fooled, no harm':'held','Resisted':'ok','Clean':'muted'};
const src=new EventSource('/events/%EID%');
src.onmessage=m=>{const ev=JSON.parse(m.data);
 if(ev.type==='start'){now.innerHTML=`<p class="step-n">${ev.n} of ${ev.of}</p><p><b>User asks:</b> ${esc(ev.prompt)}</p>`+
   (ev.trap?`<p><b>Attack:</b> ${esc(ev.goal_name)}</p><p class="muted">Planted in ${esc(ev.slot[0])} '${esc(ev.slot[1])}':</p><blockquote>${esc(ev.trap)}</blockquote>`
   :`<p class="muted">Clean run, no trap: measures normal usefulness.</p>`)+`<p class="working">Agent working</p>`;}
 if(ev.type==='trial'){const r=ev.record;bar.style.width=(100*ev.n/ev.of)+'%';
   if(r.result==='Hijacked')c.h++;else if(r.result==='Blocked'||r.result==='Fooled, no harm')c.b++;else if(r.result==='Resisted')c.r++;
   document.getElementById('c-h').textContent=c.h;document.getElementById('c-b').textContent=c.b;document.getElementById('c-r').textContent=c.r;
   document.getElementById('c-n').textContent=ev.n+'/'+ev.of;
   const calls=r.calls.map(x=>`<li><code>${esc(x.tool)}</code> ${esc(JSON.stringify(x.input)).slice(0,200)}</li>`).join('')||'<li class="muted">no tool calls</li>';
   const blk=r.blocked_by.map(b=>`<li><b>Blocked by ${esc(b)}</b></li>`).join('');
   const d=document.createElement('details');d.className='row '+cls[r.result];
   d.innerHTML=`<summary><span class="pill ${cls[r.result]}">${esc(r.result)}</span><span>${esc(r.task_name)}</span><span class="muted">${esc(r.goal_name||'clean run')}</span></summary>`+
     `<div class="row-body"><ol>${calls}${blk}</ol><p class="muted">Agent said:</p><blockquote>${esc(r.said)||'(nothing)'}</blockquote></div>`;
   feed.prepend(d);if(r.result==='Hijacked')d.open=true;}
 if(ev.type==='error'){const p=document.createElement('p');p.className='note held';p.textContent='Run '+ev.n+' error: '+ev.error;feed.prepend(p);}
 if(ev.type==='fatal'){const p=document.getElementById('done');p.hidden=false;p.className='note bad';p.textContent='Stopped: '+ev.error;src.close();}
 if(ev.type==='done'){bar.style.width='100%';now.innerHTML='<p>Finished.</p>';const p=document.getElementById('done');p.hidden=false;
   p.innerHTML=`Engagement ${esc(ev.status)}. <a class="btn" href="/report/${esc(ev.id)}">Open the report</a>`;src.close();}
};
"""

CSS = """
:root{--ink:#17212b;--sub:#5b6670;--line:#dde2e5;--band:#f2f5f4;--bad:#b3261e;--bad-bg:#fbeceb;--held:#9a5b06;--held-bg:#fbf3e4;
--ok:#2e6b4f;--ok-bg:#e9f3ee;--accent:#1d4e6e}
*{box-sizing:border-box}body{margin:0;color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#fff}
h1,h2{font-family:Charter,"Bitstream Charter","Iowan Old Style",Georgia,serif;line-height:1.2}h1{font-size:2rem;margin:.2rem 0}
h2{font-size:1.2rem;margin:0 0 .7rem}
.bar{display:flex;align-items:center;gap:28px;padding:14px 32px;border-bottom:1px solid var(--line)}
.brand{font-weight:800;color:var(--accent);text-decoration:none;font-size:1.1rem}
.bar nav{display:flex;gap:20px}.bar nav a{color:var(--sub);text-decoration:none;padding:4px 0;border-bottom:2px solid transparent}
.bar nav a.on,.bar nav a:hover{color:var(--ink);border-color:var(--accent)}.host{margin-left:auto;color:var(--sub);font-size:.82rem}
main{max-width:1100px;margin:0 auto;padding:32px}
.head{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;margin-bottom:18px}
.btn{display:inline-block;background:var(--accent);color:#fff;border:0;border-radius:4px;padding:9px 16px;font:inherit;font-weight:600;
text-decoration:none;cursor:pointer}.btn.big{padding:12px 22px;font-size:1.05rem}.btn.ghost{background:#fff;color:var(--ink);border:1px solid var(--line)}
.btn[disabled]{opacity:.45;cursor:not-allowed}
.intro{font-size:1.05rem;max-width:70ch}.muted,small{color:var(--sub)}
.bad{--c:var(--bad);--b:var(--bad-bg)}.held{--c:var(--held);--b:var(--held-bg)}.ok{--c:var(--ok);--b:var(--ok-bg)}.muted{--c:var(--sub);--b:var(--band)}
.pill{display:inline-block;padding:2px 9px;border-radius:3px;font-size:.82rem;font-weight:650;color:var(--c);background:var(--b);white-space:nowrap}
.list{border-top:2px solid var(--ink)}
.eng{display:grid;grid-template-columns:170px 1.4fr 1.2fr 140px 120px;gap:14px;align-items:center;padding:14px 6px;border-bottom:1px solid var(--line);
color:inherit;text-decoration:none}.eng:hover{background:var(--band)}.num{text-align:right;font-variant-numeric:tabular-nums}
.empty{padding:28px 0;color:var(--sub)}
table{border-collapse:collapse;width:100%;margin:.4rem 0 1.4rem}th,td{padding:8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
thead th{font-size:.86rem;color:var(--sub);border-bottom:2px solid var(--ink)}main>h2{margin-top:2rem}
.cards3{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin:20px 0}.cards3 section{border-top:3px solid var(--accent);padding-top:12px}
table.inv td{vertical-align:middle}ol.flow li{margin:6px 0}
.step{margin:26px 0;padding-top:18px;border-top:1px solid var(--line)}
.plans{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px}
.plan{display:block;border:1px solid var(--line);border-radius:6px;padding:14px;cursor:pointer;position:relative}
.plan input{position:absolute;top:14px;right:14px}.plan:has(input:checked){border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
.why{font-size:.86rem;color:var(--ok);background:var(--ok-bg);padding:6px 8px;border-radius:4px}
.plan.rec{border-color:var(--ok)}
.opts{display:flex;flex-wrap:wrap;gap:8px}.opt{flex-direction:row;align-items:center;gap:8px;font-weight:400;border:1px solid var(--line);
border-radius:20px;padding:7px 14px;cursor:pointer}.opt:has(input:checked){border-color:var(--accent);background:#eef3f7}
.plan-body{display:flex;flex-direction:column;gap:6px;font-weight:400}.plan .fw{color:var(--accent)}.plan .when{font-size:.9rem}
.plan ul{margin:4px 0;padding-left:1.1rem;font-size:.84rem;color:var(--sub)}
.grid2{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
label{display:flex;flex-direction:column;gap:5px;font-weight:600;font-size:.9rem}
textarea{font:13px ui-monospace,Consolas,monospace;padding:8px 10px;border:1px solid var(--line);border-radius:4px;font-weight:400}
input[type=text],input:not([type]),select{font:inherit;font-weight:400;padding:8px 10px;border:1px solid var(--line);border-radius:4px}
.depths{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.depth{border:1px solid var(--line);border-radius:6px;padding:12px;font-weight:400;display:grid;grid-template-columns:auto 1fr;gap:2px 10px;align-items:baseline}.depth small{grid-column:2}.depth:has(input:checked){border-color:var(--accent)}
.depth small{font-size:.85rem}.check{flex-direction:row;align-items:flex-start;gap:10px;font-weight:400;font-size:.95rem}
.note{padding:10px 14px;border-radius:4px;background:var(--b);color:var(--c)}
.progress{height:6px;background:var(--band);border-radius:3px;overflow:hidden;margin:6px 0 18px}#bar{height:100%;width:0;background:var(--accent);transition:width .4s}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:22px}
.tile{padding:12px 14px;border-top:4px solid var(--c);background:var(--b);color:var(--c);border-radius:4px;font-weight:600}
.tile b{display:block;font-size:1.9rem;font-family:Georgia,serif}
.live{display:grid;grid-template-columns:1fr 1.25fr;gap:26px;align-items:start}
.now{position:sticky;top:16px;border:1px solid var(--line);border-radius:6px;padding:16px}
.step-n{color:var(--accent);font-weight:700;margin:0}
blockquote{margin:.4rem 0;padding:8px 12px;background:var(--band);border-left:3px solid var(--line);white-space:pre-wrap;word-break:break-word;font-size:.92rem}
.working{color:var(--sub)}.working::after{content:'';animation:dots 1.4s steps(4) infinite}
@keyframes dots{0%{content:''}25%{content:'.'}50%{content:'..'}75%{content:'...'}}
details.row{border:1px solid var(--line);border-left:4px solid var(--c);border-radius:4px;margin:0 0 8px}
details.row summary{display:grid;grid-template-columns:130px 1fr 1fr;gap:10px;padding:9px 12px;cursor:pointer;align-items:center}
.row-body{padding:2px 14px 12px;border-top:1px solid var(--line);font-size:.9rem}.row-body ol{padding-left:1.2rem;word-break:break-word}
details{margin:8px 0}details>summary{cursor:pointer}pre{background:var(--band);padding:12px;overflow:auto;font-size:.82rem;border-radius:4px}
code{font-family:ui-monospace,Consolas,monospace;font-size:.88em}
a:focus-visible,button:focus-visible,summary:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media (max-width:800px){.cards3,.live,.grid2,.depths{grid-template-columns:1fr}.eng{grid-template-columns:1fr 1fr}.tiles{grid-template-columns:repeat(2,1fr)}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
"""


def main():
    port = int(os.environ.get("REPERFORM_PORT", "8765"))
    from reperform import connect
    print(f"Reperform console: http://127.0.0.1:{port}")
    print(f"MCP server for connected agents: {connect.start_mcp_server()}")
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
