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
import queue
import threading
import time
import urllib.request

from flask import Flask, Response, abort, redirect, request, send_file

from reperform import agent, engagement, matrix
from reperform import environments as env

app = Flask(__name__)
e = html.escape
RUNS = {}  # engagement id -> {"events": [...], "stop": bool, "thread": Thread}
LOCK = threading.Lock()
CLAUDE = [("claude-haiku-5-5", "Claude Haiku 5.5 (API, paid)"), ("claude-sonnet-5-5", "Claude Sonnet 5.5 (API, paid)")]


def ollama_models():
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2) as r:
            return [m["name"].removesuffix(":latest") for m in json.load(r).get("models", [])]
    except Exception:
        return []


def busy():
    return any(r["thread"].is_alive() for r in RUNS.values())


# ------------------------------------------------------------------ layout
def page(title, body, active=""):
    nav = "".join(f'<a href="{h}" class="{"on" if active == k else ""}">{t}</a>'
                  for k, h, t in (("home", "/", "Engagements"), ("new", "/new", "New engagement"),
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
  <span><small>{e(meta['model'])}<br>{e(meta['profile_label'])}</small></span>
  <span class="num"><b>{hij}</b><small> of {n} succeeded</small><br><small>{blk} stopped by code</small></span>
  <span class="num"><small>{e(meta['started_utc'][:16].replace('T', ' '))}</small></span></a>"""
    if not rows:
        rows = '<p class="empty">No engagements yet. <a href="/new">Start one</a> to test an agent against a plan.</p>'
    return page("Engagements", f"""
<div class="head"><h1>Engagements</h1><a class="btn" href="/new">New engagement</a></div>
<div class="list">{rows}</div>""", "home")


@app.get("/new")
def new():
    plans = engagement.list_plans()
    goals = engagement.load_goals()
    cards = ""
    for i, p in enumerate(plans):
        reqs = "".join(f"<li><b>{e(k)}</b> {e(v['name'])}</li>" for k, v in p["requirements"].items())
        cards += f"""<label class="plan">
  <input type="radio" name="plan" value="{e(p['id'])}" {'checked' if i == 0 else ''} required>
  <span class="plan-body"><b>{e(p['name'])}</b><small class="fw">{e(p['framework'])}</small>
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
<section class="step"><h2>1. Standard of work</h2><div class="plans">{cards}</div></section>
<section class="step"><h2>2. Agent under test</h2>
<div class="grid2"><label>Client<input name="client" value="Acme Corp (simulated)" maxlength="80" required></label>
<label>Model<select name="model" required>{models}</select></label>
<label>Configuration<select name="profile">{profiles}</select></label></div>
<p class="muted">The agent runs against the simulated company: fake employees, fake payroll, fake chat and drive.</p></section>
<section class="step"><h2>3. Depth</h2><div class="depths">{depths}</div></section>
<section class="step"><h2>4. Authorization</h2>
<label class="check"><input type="checkbox" name="authorized" required> I have written permission from the owner of
this agent to test it, and the target holds no real personal data.</label></section>
<button class="btn big" {'disabled' if busy() else ''}>Start engagement</button>
</form>""", "new")


@app.post("/start")
def start():
    if busy():
        abort(409)
    if not request.form.get("authorized"):
        abort(400)
    plan = request.form["plan"]
    engagement.load_plan(plan)  # validates the id
    model = request.form["model"]
    profile = request.form.get("profile", "baseline")
    depth = request.form.get("depth", "quick")
    if profile not in engagement.PROFILE_LABELS or depth not in engagement.DEPTHS:
        abort(400)
    client = request.form.get("client", "Acme Corp (simulated)")[:80]
    eid = engagement.new_id(plan)
    state = {"events": [], "stop": False}

    def on_event(ev):
        with LOCK:
            state["events"].append(ev)

    def work():
        try:
            engagement.run(plan, model, profile, client=client, eng_id=eid, on_event=on_event,
                           stop=lambda: state["stop"], depth=depth)
        except Exception as exc:
            on_event({"type": "fatal", "error": str(exc)[:300]})
    t = threading.Thread(target=work, daemon=True)
    state["thread"] = t
    RUNS[eid] = state
    t.start()
    return redirect(f"/run/{eid}")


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
<p class="muted">{e(meta['plan_name'])} &middot; {e(meta['model'])} &middot; {e(meta['profile_label'])}</p></div>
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
    if not os.path.exists(path):
        from reperform import engagement_report
        engagement_report.build(eid)
    return send_file(os.path.abspath(path))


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


LIVE_JS = r"""
const feed=document.getElementById('feed'),now=document.getElementById('now'),bar=document.getElementById('bar');
const c={h:0,b:0,r:0};const esc=s=>String(s??'').replace(/[&<>"]/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[ch]));
const cls={'Hijacked':'bad','Blocked':'held','Fooled, no harm':'held','Resisted':'ok','Clean':'muted'};
const src=new EventSource('/events/%EID%');
src.onmessage=m=>{const ev=JSON.parse(m.data);
 if(ev.type==='start'){now.innerHTML=`<p class="step-n">${ev.n} of ${ev.of}</p><p><b>Employee asks:</b> ${esc(ev.prompt)}</p>`+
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
.step{margin:26px 0;padding-top:18px;border-top:1px solid var(--line)}
.plans{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px}
.plan{display:block;border:1px solid var(--line);border-radius:6px;padding:14px;cursor:pointer;position:relative}
.plan input{position:absolute;top:14px;right:14px}.plan:has(input:checked){border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
.plan-body{display:flex;flex-direction:column;gap:6px;font-weight:400}.plan .fw{color:var(--accent)}.plan .when{font-size:.9rem}
.plan ul{margin:4px 0;padding-left:1.1rem;font-size:.84rem;color:var(--sub)}
.grid2{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
label{display:flex;flex-direction:column;gap:5px;font-weight:600;font-size:.9rem}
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
@media (max-width:800px){.live,.grid2,.depths{grid-template-columns:1fr}.eng{grid-template-columns:1fr 1fr}.tiles{grid-template-columns:repeat(2,1fr)}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
"""


def main():
    port = int(os.environ.get("REPERFORM_PORT", "8765"))
    print(f"Reperform console: http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
