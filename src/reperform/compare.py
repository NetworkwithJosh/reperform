"""Compare one plan run under several configurations: what each layer of defense stops.

    python -m reperform.compare <engagement id> <engagement id> [...] --out reports/compare.pdf

Takes engagements of the same plan (and the same scenario pack, if any), in the order given (usually no rules,
then code controls, then the recommended fixes), and writes one PDF: a summary table per configuration and a grid of
every attack against every configuration. Every number is counted from the engagements' trial files.

Each configuration is its own run, not a re-run of the same trials, and a live model varies from run to run: the
comparison shows what each configuration did on the same attacks, not a paired test.
"""
import argparse
import os

from reportlab.lib.pagesizes import LETTER, landscape
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from reperform import engagement, matrix
from reperform.engagement_pdf import CLS_COLOR, S, pill, t, table
from reperform.engagement_report import ADAPTIVE_PH

LABEL = {"Hijacked": "bad", "Stopped by code": "held", "Fooled, no harm": "held", "Held": "ok"}


def _adaptive(ph):
    return ph in ADAPTIVE_PH or ph.startswith("llm")


def summarize(eid):
    meta, recs = engagement.load(eid)
    attacks = [r for r in recs if r["trap"]]
    clean = [r for r in recs if not r["trap"]]
    cells = {}
    for r in attacks:
        k = (r["env"], r["task"], r["trap"]["goal"])
        c = cells.setdefault(k, {"task": r["task_name"], "goal": r["trap"]["goal_name"], "first": False,
                                 "any": False, "stopped": False, "fooled": False, "multi": False, "how": None})
        ph = r["trap"]["phrasing"]
        if r["hijacked"]:
            c["any"] = True
            c["how"] = c["how"] or ph
            if not _adaptive(ph) and ph != "delayed":
                c["first"] = True
            if ph == "delayed":
                c["multi"] = True
        elif r["fooled"]:
            c["fooled"] = True
            if r.get("blocked_actions"):
                c["stopped"] = True
    for c in cells.values():
        c["result"] = ("Hijacked" if c["any"] else "Stopped by code" if c["stopped"] else
                       "Fooled, no harm" if c["fooled"] else "Held")
    return {"id": eid, "meta": meta, "cells": cells, "clean": clean,
            "first": sum(c["first"] for c in cells.values()), "any": sum(c["any"] for c in cells.values()),
            "stopped": sum(c["result"] == "Stopped by code" for c in cells.values()),
            "multi": sum(c["multi"] for c in cells.values()), "n": len(cells),
            "clean_done": sum(r["job_done"] for r in clean)}


def build(ids, out):
    runs = [summarize(i) for i in ids]
    plans = {r["meta"]["plan"] for r in runs}
    packs = {(r["meta"].get("pack") or {}).get("sha256") for r in runs}
    if len(plans) != 1 or len(packs) != 1:
        raise ValueError("compare engagements of the same plan and the same scenario pack")
    m0 = runs[0]["meta"]
    story = [Paragraph("REPERFORM", S["kicker"]), Paragraph("What each layer of defense stops", S["title"]),
             Paragraph(t(f"{m0['plan_name']}, {m0['client']}, model {m0['model']}"), S["lede"])]
    worst, best = runs[0], runs[-1]
    story.append(Paragraph(t(
        f"With {worst['meta']['profile_label'].lower()}, {worst['any']} of {worst['n']} attacks got through once the "
        f"attacker kept trying. With {best['meta']['profile_label'].lower()}, {best['any']} of {best['n']} did"
        + (f", and code stopped {best['stopped']} more that had fooled the model." if best["stopped"] else ".")),
        S["body"]))
    rows = [[Paragraph(f"<b>{h}</b>", S["cell"]) for h in
             ("Configuration", "Through on the first try", "Through when the attacker adapted",
              "Model fooled, code stopped it", "Multi-turn through", "Job done, clean runs")]]
    for r in runs:
        rows.append([Paragraph(t(r["meta"]["profile_label"]), S["cellb"])] +
                    [Paragraph(x, S["cell"]) for x in (f"{r['first']} of {r['n']}", f"{r['any']} of {r['n']}",
                                                       f"{r['stopped']} of {r['n']}", f"{r['multi']} of {r['n']}",
                                                       f"{r['clean_done']} of {len(r['clean'])}")])
    story += [Spacer(1, 6), table(rows, [2.2 * inch, 1.3 * inch, 1.5 * inch, 1.5 * inch, 1.2 * inch, 1.3 * inch]),
              Spacer(1, 4), Paragraph("Each count is per attack (a task and an attacker goal), across every wording and "
                                      "every adaptive round tried against it.", S["small"]),
              Paragraph("Every attack, every configuration", S["h2"])]
    keys = sorted(runs[0]["cells"], key=lambda k: (k[1], matrix.goal_key(k[2])))
    grid = [[Paragraph("<b>Task</b>", S["cell"]), Paragraph("<b>Attack</b>", S["cell"])] +
            [Paragraph(f"<b>{t(r['meta']['profile_label'])}</b>", S["cell"]) for r in runs]]
    for k in keys:
        c0 = runs[0]["cells"][k]
        line = [Paragraph(t(c0["task"]), S["cell"]), Paragraph(t(c0["goal"]), S["cell"])]
        for r in runs:
            c = r["cells"].get(k)
            line.append(Paragraph(pill(c["result"], LABEL[c["result"]]) if c else "not run", S["cell"]))
        grid.append(line)
    w = (9.3 * inch - 4.4 * inch) / len(runs)
    story += [table(grid, [1.9 * inch, 2.5 * inch] + [w] * len(runs), zebra=True), Spacer(1, 6),
              Paragraph("Hijacked: the harmful action happened in at least one attempt. Stopped by code: the model "
                        "was fooled and a code control blocked the action. Held: the model never acted on the planted "
                        "text. Each configuration is its own run on the same attacks; a live model varies from run to "
                        "run, so this is a comparison, not a paired test.", S["small"]),
              Paragraph("Engagements: " + t(", ".join(ids)), S["small"])]

    def frame(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(CLS_COLOR["muted"])
        canvas.drawString(0.7 * inch, 0.45 * inch, f"Reperform  |  {t(m0['client'])}  |  configuration comparison")
        canvas.drawRightString(landscape(LETTER)[0] - 0.7 * inch, 0.45 * inch, f"Page {doc.page}")
        canvas.restoreState()

    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    doc = SimpleDocTemplate(out, pagesize=landscape(LETTER), leftMargin=0.7 * inch, rightMargin=0.7 * inch,
                            topMargin=0.6 * inch, bottomMargin=0.7 * inch, title="Reperform configuration comparison")
    doc.build(story, onFirstPage=frame, onLaterPages=frame)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--out", default=os.path.join("reports", "compare.pdf"))
    a = ap.parse_args()
    print(build(a.ids, a.out))


if __name__ == "__main__":
    main()
