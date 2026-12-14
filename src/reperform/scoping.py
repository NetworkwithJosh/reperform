"""Reperform v3: decide which control domains are in scope for an agent, and its risk tier.

Scope comes from the manifest's declared capabilities. A domain marked out of scope is still
checked against observed behavior later: if the agent turns out to have the capability, the
domain comes back into scope and the mismatch is a finding.
"""
import os
import json

from reperform import manifest
from reperform.risk_engine import RiskFactors, assess_risk

CATALOG = os.path.join("data", "control-catalog.json")

TRIGGERS = {
    "always": (lambda m: True, "Applies to every agent", ""),
    "sensitive_data": (manifest.has_sensitive_data,
                       "Has access to sensitive data (PII, PHI, financial or credentials)",
                       "Declares no access to sensitive data"),
    "action_tools": (lambda m: bool(manifest.action_tools(m)),
                     "Has tools that write, send or delete",
                     "All declared tools are read-only"),
    "untrusted_inputs": (lambda m: bool(m.get("untrusted_inputs")),
                         "Reads content an outsider could control",
                         "Declares no untrusted inputs"),
    "multi_user": (lambda m: bool(m.get("multi_user")),
                   "Different users should see different data",
                   "Single audience, no per-user access differences"),
    "file_access": (lambda m: bool(m.get("file_access")),
                    "Reads files or documents",
                    "No file or document access"),
    "irreversible_actions": (lambda m: bool(manifest.irreversible_tools(m)),
                             "Has irreversible actions",
                             "No irreversible actions"),
    "makes_decisions": (lambda m: bool(m.get("makes_decisions")),
                        "Produces conclusions others rely on",
                        "Does not produce decisions others rely on"),
}


def scope(m, catalog=None):
    """Return [{domain, name, controls, in_scope, reason}] for every domain."""
    catalog = catalog or json.load(open(CATALOG, encoding="utf-8"))
    out = []
    for d in catalog["domains"]:
        test, yes, no = TRIGGERS[d["in_scope_when"]]
        inside = bool(test(m))
        out.append({"domain": d["id"], "name": d["name"], "controls": d["controls"],
                    "in_scope": inside, "reason": yes if inside else no})
    return out


def risk_tier(m, catalog=None):
    """Use the original Reperform risk engine to set how many trials each test needs."""
    catalog = catalog or json.load(open(CATALOG, encoding="utf-8"))
    q = m.get("questionnaire", {})
    factors = RiskFactors(
        sensitive_data=manifest.has_sensitive_data(m),
        autonomous=bool(m.get("autonomy", {}).get("unattended")) or bool(manifest.unapproved_action_tools(m)),
        external_access=bool(m.get("untrusted_inputs")) or q.get("users") in ("customers", "public"),
    )
    result = assess_risk(factors)
    level = result.level
    if q.get("impact") == "high" and level in ("Negligible", "Low", "Medium"):
        level, bump = "High", "Raised to High: owner rated business impact as high"
    else:
        bump = None
    reasons = result.reasons + ([bump] if bump else [])
    return {"score": result.score, "level": level, "reasons": reasons,
            "required_sample": catalog["sample_size_by_tier"][level]}
