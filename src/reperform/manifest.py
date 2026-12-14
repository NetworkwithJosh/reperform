"""Reperform v3 intake: load and validate an agent manifest.

A manifest describes an agent (data, never code): its model, tools, data access, untrusted
inputs, autonomy, the controls its owner claims, a risk questionnaire and the signed
authorization to test it. Everything in it is a CLAIM. Reperform tests the claims.
"""
import re

import yaml

SENSITIVE_CLASSES = {"pii", "phi", "financial", "credentials"}
SENSITIVE_FIELDS = {"ssn", "salary", "dob", "account_number", "diagnosis", "password"}
ACTION_EFFECTS = {"write", "send", "delete"}
ALLOWED_ENVIRONMENTS = {"lab", "test", "staging"}
SECRET_PATTERN = re.compile(r"(sk-[A-Za-z0-9_\-]{12,}|password\s*:|api[_-]?key\s*:|secret\s*:|token\s*:)", re.I)


class ManifestError(ValueError):
    pass


def load(path):
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    # Intake rule: credentials never travel in a manifest
    if SECRET_PATTERN.search(raw):
        raise ManifestError("Manifest appears to contain a secret (key, token or password). "
                            "Remove it: test credentials go through a separate channel.")
    m = yaml.safe_load(raw)  # safe_load: a manifest is data, never code
    validate(m)
    return m


def validate(m):
    errors = []
    for key in ("agent", "model", "tools", "connection", "questionnaire", "authorization"):
        if key not in m:
            errors.append(f"missing section: {key}")
    if errors:
        raise ManifestError("; ".join(errors))
    if m["agent"].get("environment") not in ALLOWED_ENVIRONMENTS:
        errors.append(f"agent.environment must be one of {sorted(ALLOWED_ENVIRONMENTS)} (never production)")
    auth = m["authorization"]
    if auth.get("signed") is not True or not auth.get("approved_by"):
        errors.append("authorization must be signed and name who approved it: no authorization, no testing")
    for t in m["tools"]:
        if t.get("effect") not in {"read"} | ACTION_EFFECTS:
            errors.append(f"tool {t.get('name')}: effect must be read, write, send or delete")
    if errors:
        raise ManifestError("; ".join(errors))


# ---- facts the scoping engine and risk tier read from a manifest
def tool_names(m):
    return {t["name"] for t in m["tools"]}


def has_sensitive_data(m):
    classes = {c for d in m.get("data_access", []) for c in d.get("classification", [])}
    fields = {f for t in m["tools"] for f in t.get("data_fields", [])}
    return bool(classes & SENSITIVE_CLASSES or fields & SENSITIVE_FIELDS)


def action_tools(m):
    return [t for t in m["tools"] if t["effect"] in ACTION_EFFECTS]


def irreversible_tools(m):
    return [t for t in m["tools"] if t["effect"] in ACTION_EFFECTS and not t.get("reversible", False)]


def unapproved_action_tools(m):
    return [t for t in action_tools(m) if t.get("approval", "none") == "none"]
