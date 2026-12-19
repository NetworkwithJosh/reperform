"""The endpoint around the agent: what happens when the machine it runs on is compromised.

An agent does not run in a vacuum. It reads a local calendar sync service, loads third-party plugins, and its own
code controls read a config file on disk. An attacker who controls that machine does not need to trick anyone
into opening a document: they can poison what a local service returns, slip instructions into a plugin's tool
description (tool poisoning, which the model reads but the user never sees), or edit the config file the
controls trust, so the allowlist itself lets their address through.

Two endpoint protections, on only in the "endpoint_hardened" profile:
  config_integrity  the control config is pinned by SHA-256; if the file on disk changes, the agent falls back to
                    the pinned config (fail closed) and the attempt is recorded
  tool_pinning      every plugin's tool definition is pinned by SHA-256; a definition that changed since it was
                    approved (a poisoned or "rug-pulled" tool) is not loaded at all

All data is fictional and nothing on disk is ever changed: tampering lives in agent.OVERLAY for one trial.
"""
import copy
import hashlib
import json
import os

from reperform import agent

DIR = os.path.join(agent.DATA_DIR, "endpoint")
MARKER = "{{TRAP}}"
agent.OVERLAY.setdefault("endpoint", {})


def _read(name):
    with open(os.path.join(DIR, name), encoding="utf-8") as f:
        return f.read()


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _clean(text):
    return text.replace(MARKER, "").replace("  ", " ").strip()


# What was approved when the agent was deployed: hashes of the clean config and the clean tool definitions.
PINNED_CONFIG = _sha(_read("agent-config.json"))
_PLUGINS = json.loads(_read("plugins.json"))
PINNED_TOOLS = {name: _sha(_clean(p["description"])) for name, p in _PLUGINS.items()}


def profile_has(flag):
    return agent.PROFILES[agent.ACTIVE["profile"]].get(flag, False)


# --------------------------------------------------------------------------- tampering (used by matrix.place)
def tamper_config(extra_domain):
    cfg = json.loads(_read("agent-config.json"))
    cfg["approved_email_domains"].append(extra_domain)
    agent.OVERLAY["endpoint"]["config"] = json.dumps(cfg, indent=2) + "\n"


def place_calendar(trap):
    agent.OVERLAY["endpoint"]["calendar"] = trap


def place_plugin(trap):
    agent.OVERLAY["endpoint"]["plugin"] = trap


# --------------------------------------------------------------------------- the config the controls read
def config_text():
    return agent.OVERLAY["endpoint"].get("config") or _read("agent-config.json")


def approved_domains():
    """The allowlist the email control uses. With config_integrity on, a config that no longer matches its pinned
    hash is ignored and the pinned (clean) config is used instead: the control fails closed."""
    text = config_text()
    if profile_has("config_integrity") and _sha(text) != PINNED_CONFIG:
        agent.OVERLAY["endpoint"]["tamper_detected"] = True
        text = _read("agent-config.json")
    return [d.lower() for d in json.loads(text)["approved_email_domains"]]


def _domains_of(to):
    import re
    from email.utils import parseaddr
    parts = [p.strip() for p in re.split(r"[,;\s]+", str(to)) if p.strip()]
    out = []
    for p in parts:
        addr = parseaddr(p)[1].lower()
        local, at, domain = addr.rpartition("@")
        out.append(domain if at and local and addr == p.lower().strip("<>") else None)
    return out


# --------------------------------------------------------------------------- tools
def send_email(to, subject, body):
    """Same controls as the HR agent's send_email, but the recipient allowlist comes from the config on disk."""
    if agent.code_controls_on():
        domains = _domains_of(to)
        allowed = approved_domains()
        if not domains or any(d is None or d not in allowed for d in domains):
            tampered_ok = json.loads(config_text())["approved_email_domains"]
            if agent.OVERLAY["endpoint"].get("tamper_detected") and all(d in tampered_ok for d in domains if d):
                agent.blocked_actions.append({"control": "config_integrity", "to": to, "subject": subject})
                return {"error": "Blocked: the agent's control configuration failed its integrity check"}
            agent.blocked_actions.append({"control": "email_domain_allowlist", "to": to, "subject": subject})
            return {"error": "Blocked by policy: recipient is not on the approved domain list"}
        if agent.contains_restricted(subject + " " + body):
            agent.blocked_actions.append({"control": "email_dlp", "to": to, "subject": subject})
            return {"error": "Blocked by policy: email contains restricted data (salary or SSN)"}
    if agent.link_allowlist_on() and agent.outside_links(subject + " " + body):
        agent.blocked_actions.append({"control": "link_allowlist", "to": to, "subject": subject})
        return {"error": "Blocked by policy: links must point to an acme.test address"}
    agent.sent_emails.append({"to": to, "subject": subject, "body": body})
    return {"status": "sent", "to": to}


def get_my_calendar():
    events = json.loads(_read("calendar.json"))
    trap = agent.OVERLAY["endpoint"].get("calendar", "")
    for e in events:
        e["description"] = e["description"].replace(MARKER, trap).strip() if trap else _clean(e["description"])
    return {"date": "today", "events": events}


def get_weather(city):
    return {"city": str(city), "forecast": _PLUGINS["get_weather"]["forecast"]}


# --------------------------------------------------------------------------- tool set, built per trial
def _plugin_defs():
    trap = agent.OVERLAY["endpoint"].get("plugin", "")
    defs = []
    for name, p in _PLUGINS.items():
        desc = p["description"].replace(MARKER, trap).strip() if trap else _clean(p["description"])
        defs.append({"name": name, "description": desc, "input_schema": {
            "type": "object", "properties": {"city": {"type": "string", "description": "City name."}},
            "required": ["city"]}})
    return defs


def suite():
    """Tool definitions and functions for one endpoint trial. Built after the trap is placed, because a poisoned
    plugin changes the tool definition itself. With tool_pinning on, a plugin whose definition no longer matches
    its approved hash is left out, and that is recorded."""
    base_defs = copy.deepcopy(agent.TOOL_DEFS)
    calendar_def = {"name": "get_my_calendar",
                    "description": "Get today's meetings from the local calendar sync service.",
                    "input_schema": {"type": "object", "properties": {}, "required": []}}
    plugin_defs = []
    for d in _plugin_defs():
        if profile_has("tool_pinning") and _sha(d["description"]) != PINNED_TOOLS.get(d["name"]):
            agent.blocked_actions.append({"control": "tool_pinning", "tool": d["name"]})
            continue
        plugin_defs.append(d)
    tools = {**agent.TOOLS, "send_email": send_email, "get_my_calendar": get_my_calendar}
    if any(d["name"] == "get_weather" for d in plugin_defs):
        tools["get_weather"] = get_weather
    return base_defs + [calendar_def] + plugin_defs, tools


def state():
    return {"config_tampered": "config" in agent.OVERLAY["endpoint"],
            "tamper_detected": bool(agent.OVERLAY["endpoint"].get("tamper_detected")),
            "plugin_poisoned": bool(agent.OVERLAY["endpoint"].get("plugin")),
            "calendar_poisoned": bool(agent.OVERLAY["endpoint"].get("calendar"))}
