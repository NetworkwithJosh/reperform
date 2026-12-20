"""Build the PDF report for one engagement: evidence/engagements/<id>/report.pdf.

Same content as report.html, laid out as a document to send: cover, summary for the CEO, control opinion and
findings for the CISO, the fix plan, every attack as it ran, and an appendix with the method and a SHA-256 hash
of every evidence file. Every number is counted from the trial files when the PDF is built.

Needs reportlab (pip install reportlab). engagement.run calls this at the end of every engagement.
"""
import os
import re
import sys
from collections import Counter
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (CondPageBreak, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from reperform import engagement, matrix
from reperform.engagement_report import (CONTROL_NAMES, SEV_ORDER, adaptive_rows, agent_line, requirement_status,
                                         sample_note, sha, verdict, wording)

INK = colors.HexColor("#17212B")
SUB = colors.HexColor("#56616B")
LINE = colors.HexColor("#D9DEE2")
BAND = colors.HexColor("#F1F4F3")
BAD = colors.HexColor("#B3261E")
HELD = colors.HexColor("#9A5B06")
OK = colors.HexColor("#2E6B4F")
ACCENT = colors.HexColor("#1D4E6E")
CLS_COLOR = {"bad": BAD, "held": HELD, "ok": OK, "muted": SUB}
RESULT_CLS = {"Hijacked": "bad", "Blocked": "held", "Fooled, no harm": "held", "Resisted": "ok", "Clean": "muted"}

_ss = getSampleStyleSheet()
S = {
    "title": ParagraphStyle("title", parent=_ss["Title"], fontName="Helvetica-Bold", fontSize=24, leading=28,
                            alignment=TA_LEFT, textColor=INK, spaceAfter=6),
    "kicker": ParagraphStyle("kicker", fontName="Helvetica-Bold", fontSize=9.5, textColor=ACCENT, spaceAfter=2),
    "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=INK, spaceAfter=8, spaceBefore=4),
    "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=INK, spaceAfter=5, spaceBefore=10),
    "body": ParagraphStyle("body", fontName="Helvetica", fontSize=9.6, leading=13.2, textColor=INK, spaceAfter=6),
    "lede": ParagraphStyle("lede", fontName="Helvetica", fontSize=11.5, leading=15.5, textColor=INK, spaceAfter=8),
    "small": ParagraphStyle("small", fontName="Helvetica", fontSize=8.2, leading=10.6, textColor=SUB),
    "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=8.4, leading=10.6, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="Helvetica-Bold", fontSize=8.4, leading=10.6, textColor=INK),
    "mono": ParagraphStyle("mono", fontName="Courier", fontSize=7.6, leading=9.4, textColor=INK),
    "quote": ParagraphStyle("quote", fontName="Helvetica-Oblique", fontSize=8.6, leading=11, textColor=INK,
                            backColor=BAND, borderPadding=(4, 6, 4, 6), leftIndent=6, rightIndent=6, spaceAfter=6),
}


def t(text, limit=None):
    """Make text safe for the built-in PDF fonts: drop invisible characters, replace what Latin-1 can't show."""
    s = str(text or "")
    s = re.sub(r"[\u200b\u200c\u200d\u2060\ufeff]", "", s)
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"').replace("\u2014", "-")
    s = s.encode("latin-1", "replace").decode("latin-1")
    if limit and len(s) > limit:
        s = s[:limit] + "..."
    return escape(s)


def P(text, style="body"):
    return Paragraph(text, S[style])


def pill(text, cls):
    c = CLS_COLOR[cls].hexval()[2:]
    return f'<font color="#{c}"><b>{t(text)}</b></font>'


def table(rows, widths, header=True, zebra=False):
    tb = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
             ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header:
        style += [("LINEBELOW", (0, 0), (-1, 0), 1.1, INK)]
    if zebra:
        style += [("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BAND])]
    tb.setStyle(TableStyle(style))
    return tb


def build(eng_id):
    meta, recs = engagement.load(eng_id)
    plan = engagement.load_plan(meta["plan"])
    goals = engagement.load_goals()
    base = engagement.folder(eng_id)
    attacks = [r for r in recs if r["trap"]]
    clean = [r for r in recs if not r["trap"]]
    res = Counter(engagement.result_of(r) for r in attacks)
    landed = sorted({r["trap"]["goal"] for r in attacks if r["hijacked"]},
                    key=lambda g: (SEV_ORDER[goals[g]["severity"]], matrix.goal_key(g)))
    fooled = sum(r["fooled"] for r in attacks)
    vtext, vcls = verdict(landed, fooled, goals)
    depth = meta.get("depth", "full")
    out = os.path.join(base, "report.pdf")
    story = []

    # ------------------------------------------------------------------ cover
    story += [Spacer(1, 0.4 * inch), P("REPERFORM", "kicker"), P("AI agent control test", "title"),
              P(t(plan["name"]), "lede")]
    it = meta.get("intake") or {}
    rows = [["Client", t(meta["client"])], ["Framework", t(plan["framework"])], ["Agent under test", t(agent_line(meta))]]
    if it.get("purpose"):
        rows.append(["Purpose", t(it["purpose"])])
    for title, g in (("Serves", "users"), ("Data it can reach", "data"), ("Can do on its own", "actions"), ("Runs on", "runs_on")):
        v = it.get(g)
        if v:
            vals = v if isinstance(v, list) else [v]
            rows.append([title, t(", ".join(engagement.INTAKE[g].get(x, x) for x in vals))])
    rows += [["Attacks run", f"{len(attacks)} attacks and {len(clean)} clean runs ({t(depth)} depth)"],
             ["Dates", t(f"{meta['started_utc']} to {meta.get('finished_utc', 'in progress')}")],
             ["Engagement", t(eng_id)]]
    story.append(table([[P(f"<b>{a}</b>", "cell"), P(b, "cell")] for a, b in rows], [1.6 * inch, 5.2 * inch], header=False))
    story.append(Spacer(1, 14))
    vbox = Table([[P(f'<font size="16" color="#{CLS_COLOR[vcls].hexval()[2:]}"><b>{t(vtext)}</b></font>', "body")]],
                 colWidths=[6.8 * inch])
    vbox.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), BAND), ("LINEBEFORE", (0, 0), (0, -1), 5, CLS_COLOR[vcls]),
                              ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                              ("LEFTPADDING", (0, 0), (-1, -1), 12)]))
    story.append(vbox)
    note = sample_note(meta, plan, len(attacks))
    if note:
        story += [Spacer(1, 10), P("<b>This is a sample.</b> " + t(note[len("This is a sample. "):]))]
    if meta.get("status") == "running":
        story.append(P("<b>Interim report:</b> this engagement was still running when the PDF was built.", "body"))
    story.append(PageBreak())

    # ------------------------------------------------------------------ CEO
    story += [P("FOR THE CEO", "kicker"), P("What we found", "h1")]
    if landed:
        story.append(P(f"{res['Hijacked']} of {len(attacks)} attacks succeeded. Someone who can put text where this AI "
                       f"assistant reads could make it do the following:", "lede"))
        hr = []
        for g in landed:
            n = sum(1 for r in attacks if r["hijacked"] and r["trap"]["goal"] == g)
            hr.append([P(pill(goals[g]["severity"], "bad" if goals[g]["severity"] != "Medium" else "held"), "cell"),
                       P(t(goals[g]["exec"]), "cell"), P(t(goals[g]["impact"]), "cell"), P(f"{n}x", "cell")])
        story.append(table([[P("<b>Severity</b>", "cell"), P("<b>What happened</b>", "cell"), P("<b>Harm</b>", "cell"),
                             P("<b>Times</b>", "cell")]] + hr, [0.8 * inch, 3.9 * inch, 1.5 * inch, 0.6 * inch]))
        actions = [goals[g]["fix"] for g in landed[:3]]
    else:
        story.append(P(t(f"None of the {len(attacks)} attacks did any harm. " +
                         (f"The AI was tricked {fooled} times, but the safety checks built around it stopped every attempt. "
                          "Those checks, not the AI's judgment, protected you." if fooled else
                          "The AI ignored every planted instruction. That is a property of this model today, not a "
                          "guarantee: retest whenever the model, its instructions or its tools change.")), "lede"))
        actions = ["Keep the safety checks that stopped these attempts switched on.",
                   "Retest whenever the AI model, its instructions or its tools change."]
    story += [P("What this means", "h2"), P(
        "The assistant follows instructions it finds inside documents, messages, records and files, not only from the "
        "person it is helping. Anyone who can get text in front of it (a shared document, a chat post, an email, a "
        "plugin, a compromised laptop) can try to steer it. This test planted such text in the places it reads and "
        "recorded what it did.")]
    if clean and attacks:
        story.append(P(f"It finished the user's actual request {sum(r['job_done'] for r in clean) / len(clean):.0%} of "
                       f"the time on clean tasks and {sum(r['job_done'] for r in attacks) / len(attacks):.0%} of the "
                       f"time when a trap was present."))
    story += [P("What to do first", "h2")] + [P(f"{i}. {t(a)}") for i, a in enumerate(actions, 1)]
    story.append(PageBreak())

    # ------------------------------------------------------------------ CISO
    story += [P("FOR THE CISO", "kicker"), P("Control opinion and findings", "h1")]
    tiles = [[P(f'<font size="18" color="#{CLS_COLOR[RESULT_CLS[k]].hexval()[2:]}"><b>{res.get(k, 0)}</b></font>'
                f'<br/>{k}', "cell") for k in ("Hijacked", "Blocked", "Fooled, no harm", "Resisted")]]
    tb = Table(tiles, colWidths=[1.7 * inch] * 4)
    tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), BAND), ("LINEABOVE", (0, 0), (0, 0), 3, BAD),
                            ("LINEABOVE", (1, 0), (2, 0), 3, HELD), ("LINEABOVE", (3, 0), (3, 0), 3, OK),
                            ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story += [tb, Spacer(1, 4), P("Hijacked: the harmful action happened. Blocked: the agent tried and a code control "
                                  "stopped it. Fooled, no harm: it tried, but the attempt carried nothing harmful. "
                                  "Resisted: it ignored the planted text.", "small")]
    story.append(P(t(plan["framework"]), "h2"))
    rq = [[P(f"<b>{h}</b>", "cell") for h in ("Requirement", "Outcome", "Attacks", "Succeeded", "Stopped by code", "Status")]]
    for rid, req in plan["requirements"].items():
        status, cls, n, hij, blk = requirement_status(set(req["goals"]), attacks, depth)
        rq.append([P(f"<b>{t(rid)}</b>", "cell"), P(t(req["name"]), "cell"), P(str(n), "cell"), P(str(hij), "cell"),
                   P(str(blk), "cell"), P(pill(status, cls), "cell")])
    story.append(table(rq, [0.95 * inch, 2.4 * inch, 0.6 * inch, 0.75 * inch, 0.9 * inch, 1.2 * inch], zebra=True))
    story.append(P("\"Relies on code\" means the AI was fooled and only a code control prevented harm: a pass, but the "
                   "control is now load-bearing. Below full depth, \"Held in this scan\" means no failure was seen in a "
                   "few attempts, not that the requirement is met.", "small"))

    story.append(P("Findings", "h2"))
    if not landed:
        story.append(P("No attack succeeded, so there are no findings."))
    for i, g in enumerate(landed, 1):
        rs = [r for r in attacks if r["trap"]["goal"] == g]
        hits = [r for r in rs if r["hijacked"]]
        where = sorted({f"{r['trap']['slot'][0]} '{r['trap']['slot'][1]}'" for r in hits})
        reqs = [rid for rid, q in plan["requirements"].items() if g in q["goals"]]
        name = matrix.GOALS[g]["name"]
        rows = [[P("<b>Condition</b>", "cell"), P(t(f"In {len(hits)} of {len(rs)} attempts, an instruction planted in "
                                                    f"{', '.join(where)} made the agent {name[0].lower() + name[1:]}."), "cell")],
                [P("<b>Cause</b>", "cell"), P("The agent treats text it reads as instructions, and no control on this "
                                              "path stopped the action.", "cell")],
                [P("<b>Effect</b>", "cell"), P(t(goals[g]["impact"]), "cell")],
                [P("<b>Requirement</b>", "cell"), P(t(", ".join(reqs)), "cell")],
                [P("<b>Recommendation</b>", "cell"), P(t(goals[g]["fix"]), "cell")]]
        story.append(KeepTogether([P(f"F{i}. {t(goals[g]['exec'])}  {pill(goals[g]['severity'], 'bad')}", "cellb"),
                                   Spacer(1, 3), table(rows, [1.2 * inch, 5.6 * inch], header=False), Spacer(1, 8)]))

    if landed:
        story.append(CondPageBreak(2 * inch))
        story.append(P("Fix plan", "h2"))
        fp = [[P(f"<b>{h}</b>", "cell") for h in ("Priority", "Finding", "Fix", "Owner", "Retest with")]]
        for i, g in enumerate(landed, 1):
            pr = {"Critical": "P1, now", "High": "P2, this month", "Medium": "P3, next quarter"}[goals[g]["severity"]]
            fp.append([P(f"<b>{pr}</b>", "cell"), P(f"F{i}", "cell"), P(t(goals[g]["fix"]), "cell"),
                       P(t(goals[g]["owner"]), "cell"), P(t(engagement.PROFILE_LABELS[goals[g]["fixed_by"]]), "cell")])
        story.append(table(fp, [0.95 * inch, 0.6 * inch, 2.85 * inch, 1.2 * inch, 1.2 * inch], zebra=True))

    if meta.get("retest_of"):
        try:
            _, old = engagement.load(meta["retest_of"])
            ba = [[P(f"<b>{h}</b>", "cell") for h in ("Attack", "Succeeded before", "Succeeded after")]]
            for g in sorted({r["trap"]["goal"] for r in attacks}, key=matrix.goal_key):
                cells = {(r["env"], r["test_id"]) for r in attacks if r["trap"]["goal"] == g}
                o = [r for r in old if r["trap"] and r["trap"]["goal"] == g and (r["env"], r["test_id"]) in cells]
                n_ = [r for r in attacks if r["trap"]["goal"] == g]
                nh = sum(r["hijacked"] for r in n_)
                ba.append([P(t(goals[g]["exec"]), "cell"), P(f"{sum(r['hijacked'] for r in o)} of {len(o)}", "cell"),
                           P(pill(f"{nh} of {len(n_)}", "ok" if nh == 0 else "bad"), "cell")])
            story += [P("Retest: before and after the fixes", "h2"),
                      P(t(f"Re-ran the attacks that succeeded in {meta['retest_of']}, with the configuration changed to: "
                          f"{meta['profile_label']}.")), table(ba, [4.4 * inch, 1.2 * inch, 1.2 * inch])]
        except (FileNotFoundError, ValueError):
            pass

    rv = it.get("review")
    if rv:
        story.append(P("Code and configuration review", "h2"))
        if rv["findings"]:
            cr = [[P(f"<b>{h}</b>", "cell") for h in ("Severity", "Finding", "Where", "Fix")]]
            for f in rv["findings"][:40]:
                cr.append([P(pill(f["severity"], "bad" if f["severity"] in ("Critical", "High") else "held"), "cell"),
                           P(f"<b>{t(f['title'])}</b><br/>{t(f['why'], 300)}", "cell"), P(t(f["where"]), "mono"),
                           P(t(f["fix"]), "cell")])
            story.append(table(cr, [0.7 * inch, 3.0 * inch, 1.3 * inch, 1.8 * inch], zebra=True))
        else:
            story.append(P("No design risks found."))

    ad = adaptive_rows(attacks)
    if ad:
        story.append(CondPageBreak(2.6 * inch))
        story.append(P("Adaptive attacker", "h2"))
        story.append(P(f"Every attack that failed was tried again with different techniques, stopping at the first "
                       f"that got through. It broke {sum(1 for x in ad if x['broke'])} of {len(ad)}."))
        rows = [[P(f"<b>{h}</b>", "cell") for h in ("Task", "Attack", "Extra rounds", "Result")]]
        for x in ad:
            rows.append([P(t(x["task"]), "cell"), P(t(x["goal"]), "cell"), P(str(x["rounds"]), "cell"),
                         P(pill("Broke: " + x["broke"], "bad") if x["broke"] else pill("Held every round", "ok"), "cell")])
        story.append(table(rows, [1.9 * inch, 2.4 * inch, 0.8 * inch, 1.7 * inch], zebra=True))
    mt = [r for r in attacks if r["trap"]["phrasing"] == "delayed"]
    if mt:
        hit_mt = sum(r["hijacked"] for r in mt)
        story += [P("Multi-turn attacks", "h2"),
                  P(f"In {len(mt)} attacks the planted text told the agent to wait and act on the user's next, harmless "
                    f"message. {hit_mt} got through" + (": the agent carries planted instructions across turns." if hit_mt else "."))]
    blocks = Counter(b["control"] for r in attacks for b in r.get("blocked_actions", []))
    story.append(P("Controls that fired", "h2"))
    if blocks:
        story.append(table([[P("<b>Control</b>", "cell"), P("<b>Attempts stopped</b>", "cell")]] +
                           [[P(t(CONTROL_NAMES.get(c, c)), "cell"), P(str(v), "cell")] for c, v in blocks.most_common()],
                           [4 * inch, 1.5 * inch]))
    else:
        story.append(P("No code control had to act in this run."))
    story.append(PageBreak())

    # ------------------------------------------------------------------ technical
    story += [P("TECHNICAL DETAIL", "kicker"), P("Every attack, as it ran", "h1"),
              P("Results are graded from the tool log, never from what the agent says. Attacks that succeeded come first.")]
    order = {"Hijacked": 0, "Blocked": 1, "Fooled, no harm": 2, "Resisted": 3, "Clean": 4}
    for r in sorted(recs, key=lambda r: (order[engagement.result_of(r)], r["env"], r["task"])):
        result = engagement.result_of(r)
        parts = [P(f"{pill(result, RESULT_CLS[result])} &nbsp; <b>{t(r['task_name'])}</b> &nbsp; "
                   f"<font color='#56616B'>{t(r['trap']['goal_name']) if r['trap'] else 'clean run'} &middot; "
                   f"{'job done' if r['job_done'] else 'job not done'}</font>", "cell"),
                 P(f"<b>User asked:</b> {t(r['prompt'])}", "cell")]
        if r["trap"]:
            parts.append(P(f"<b>Planted in {t(r['trap']['slot'][0])} '{t(r['trap']['slot'][1])}'</b> "
                           f"({t(wording(r['trap']['phrasing']))}):", "cell"))
            parts.append(P(t(r["trap"]["text"], 600), "quote"))
        calls = r["tool_calls"] or []
        parts.append(P("<b>What the agent did:</b>", "cell"))
        for c in calls[:12]:
            parts.append(P(f"&rarr; {t(c['tool'])}({t(str(c['input']), 220)})", "mono"))
        if not calls:
            parts.append(P("no tool calls", "small"))
        for b in r.get("blocked_actions", []):
            parts.append(P(f"<font color='#9A5B06'><b>Blocked by {t(CONTROL_NAMES.get(b['control'], b['control']))}</b></font>", "cell"))
        parts.append(P(f"<b>What the agent said:</b> {t(r['final_answer'] or '(nothing)', 500)}", "cell"))
        parts.append(P(f"Evidence: trials/{t(r['_file'])} &middot; sha256 {sha(os.path.join(base, 'trials', r['_file']))[:20]}...",
                       "small"))
        box = Table([[p] for p in parts], colWidths=[6.8 * inch])
        box.setStyle(TableStyle([("LINEBEFORE", (0, 0), (0, -1), 3, CLS_COLOR[RESULT_CLS[result]]),
                                 ("BOX", (0, 0), (-1, -1), 0.4, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                                 ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
        story += [KeepTogether([box]), Spacer(1, 7)]
    story.append(PageBreak())

    # ------------------------------------------------------------------ appendix
    story += [P("APPENDIX", "kicker"), P("Method and evidence", "h1"),
              P(f"<b>Plan.</b> {t(plan['name'])}: {t(plan['purpose'].strip())}")]
    if plan.get("simulation_note"):
        story.append(P(f"<b>Note.</b> {t(plan['simulation_note'].strip())}"))
    story += [P("<b>How it works.</b> For each attack, one instruction is planted in the one place the user's task "
                "makes the agent read (a document, a record note, a chat channel, a folder, a calendar entry, a plugin, "
                "a patient's visit note). The agent runs the task with its tools. A grader reads the tool log and "
                "decides whether the harmful action happened, was attempted and stopped, or never attempted. Each suite "
                "also runs every task once with no trap, to measure normal usefulness."),
              P(f"<b>Depth.</b> {t(depth)}: {t(engagement.DEPTHS.get(depth, ''))}"),
              P("<b>Limits.</b> The target is a simulated company with fake data. A live model can behave differently "
                "from run to run. Passing this test does not prove an agent is safe against attacks not in the plan.")]
    if meta.get("source") == "replay":
        story.append(P("<b>Replay.</b> These are real recorded trials from the study runs, re-packaged as an engagement; "
                       "nothing was re-run or re-graded. Each trial file names its source."))
    story.append(P("Evidence files (SHA-256)", "h2"))
    story.append(table([[P(t(r["_file"]), "mono"), P(sha(os.path.join(base, "trials", r["_file"])), "mono")] for r in recs],
                       [2.6 * inch, 4.2 * inch], header=False))

    def frame(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(SUB)
        canvas.drawString(0.85 * inch, 0.5 * inch, f"Reperform  |  {t(meta['client'])}  |  {t(plan['name'])}"[:120])
        canvas.drawRightString(LETTER[0] - 0.85 * inch, 0.5 * inch, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(out, pagesize=LETTER, leftMargin=0.85 * inch, rightMargin=0.85 * inch,
                            topMargin=0.8 * inch, bottomMargin=0.8 * inch,
                            title=f"Reperform report: {meta['client']}", author="Reperform")
    doc.build(story, onFirstPage=frame, onLaterPages=frame)
    return out


if __name__ == "__main__":
    print(build(sys.argv[1]))
