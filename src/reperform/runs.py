"""Run isolation for evidence (v2).

Every test run writes to its own folder, evidence/runs/<run_id>/, and an evidence file can
never be overwritten. v1 wrote straight into evidence/<profile>/, so a quick demo re-run
silently replaced the assessed evidence (the hash manifest caught it on 2026-12-11).

Set REPERFORM_RUN_ID (or the older AEGIS_RUN_ID) to group several processes into one run; otherwise each process gets a
UTC timestamp id.
"""
import os
from datetime import datetime, timezone

RUNS_ROOT = os.path.join("evidence", "runs")
_run_id = None


def run_id():
    global _run_id
    if _run_id is None:
        _run_id = os.getenv("REPERFORM_RUN_ID") or os.getenv("AEGIS_RUN_ID") or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return _run_id


def run_dir():
    return os.path.join(RUNS_ROOT, run_id())


def write_new(path, text):
    """Write a new evidence file. Refuses to overwrite: evidence is append-only."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as f:  # "x" fails if the file already exists
            f.write(text)
    except FileExistsError:
        raise SystemExit(f"Refusing to overwrite evidence: {path} already exists. "
                         "Evidence is append-only; use a new REPERFORM_RUN_ID for a new run.")
    return path
