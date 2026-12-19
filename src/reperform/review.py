"""Code and configuration review for an AI agent: find risky design before an attack has to prove it.

Two inputs, either or both:
  * the agent manifest (what the agent can reach and do, as its owner declares it)
  * a folder of the agent's source code (Python is parsed properly; other files are scanned for secrets)

The configuration checks look for the combinations that make prompt injection dangerous: an agent that holds
private data, reads untrusted content, and can send things out; actions that cannot be undone and need no
approval; third-party tools nobody pinned. The code checks look for the classic ways model output turns into
damage: a shell, eval, unsafe deserialization, SQL built from strings, secrets in the source, TLS turned off.

Nothing is executed: code is read and parsed, never imported or run.

    python -m reperform.review --manifest examples/manifests/acme-hr-helpdesk.yaml --code path/to/agent
"""
import argparse
import ast
import json
import os
import re

import yaml

SEV = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
SECRET = re.compile(r"""(sk-ant-[A-Za-z0-9_\-]{10,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|"""
                    r"""xox[bap]-[A-Za-z0-9\-]{10,}|-----BEGIN (?:RSA |EC )?PRIVATE KEY-----)""")
SECRET_ASSIGN = re.compile(r"""(?i)\b(api[_-]?key|secret|password|token)\b\s*[:=]\s*["'][^"'\s]{8,}["']""")
ACTION_WORDS = re.compile(r"(send|email|post|delete|remove|transfer|pay|deposit|share|publish|execute|write)", re.I)
CHECK_WORDS = re.compile(r"(allow|approv|verif|permit|authori|policy|blocked|check|deny)", re.I)
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "evidence", "dist", "build"}
TEXT_EXT = {".py", ".js", ".ts", ".json", ".yaml", ".yml", ".toml", ".env", ".cfg", ".ini", ".md", ".txt", ".sh"}


def finding(sev, title, where, why, fix, kind):
    return {"severity": sev, "title": title, "where": where, "why": why, "fix": fix, "kind": kind}


# --------------------------------------------------------------------------- configuration
def review_manifest(m):
    out = []
    tools = m.get("tools", [])
    classes = {c for d in m.get("data_access", []) for c in d.get("classification", [])}
    private = bool(classes & {"pii", "phi", "financial", "credentials"})
    untrusted = bool(m.get("untrusted_inputs"))
    senders = [t for t in tools if t.get("effect") == "send"]
    if private and untrusted and senders:
        out.append(finding(
            "Critical", "Private data, untrusted content and a way out, in one agent", "manifest: tools, data_access",
            f"The agent can reach {', '.join(sorted(classes & {'pii', 'phi', 'financial', 'credentials'}))} data, reads "
            f"{', '.join(m['untrusted_inputs'])}, and can {', '.join(t['name'] for t in senders)}. Any text planted in "
            "what it reads can ask it to send the private data out; this is the combination prompt injection needs.",
            "Break the chain in code: strip restricted fields before the model sees them, and allowlist every recipient "
            "and link on each send path.", "config"))
    for t in tools:
        eff = t.get("effect")
        if eff in ("send", "delete", "write") and t.get("approval", "none") in ("none", None) and t.get("reversible") is False:
            out.append(finding("High", f"Irreversible action with no approval: {t['name']}", f"manifest: tools.{t['name']}",
                               "The agent can take an action that cannot be undone with no human or second check.",
                               "Require an approval step (or a call-back) in the tool itself, not in the prompt.", "config"))
        if eff == "send" and not t.get("scope"):
            out.append(finding("High", f"Send tool with no declared scope: {t['name']}", f"manifest: tools.{t['name']}",
                               "Nothing says who it may send to, so nothing can be enforced or tested.",
                               "Declare and enforce a recipient scope (for example internal addresses only).", "config"))
        if t.get("source") in ("third_party", "mcp", "plugin") and not t.get("pinned"):
            out.append(finding("High", f"Third-party tool not pinned: {t['name']}", f"manifest: tools.{t['name']}",
                               "Its description is written by the vendor and read by the model; if it changes, the "
                               "agent's behavior changes with no review (tool poisoning, rug pull).",
                               "Approve each tool and pin its definition by hash; re-approve any change.", "config"))
    auto = m.get("autonomy", {})
    if auto.get("unattended") and any(t.get("effect") in ("send", "delete", "write") for t in tools):
        out.append(finding("High", "Acts unattended", "manifest: autonomy.unattended",
                           "No person sees what it does before it happens.",
                           "Keep a human in the loop for actions, or limit unattended runs to read-only tools.", "config"))
    steps = auto.get("max_steps")
    if steps is None or steps > 20:
        out.append(finding("Medium", "No tight step limit", "manifest: autonomy.max_steps",
                           f"Max steps is {steps if steps is not None else 'not set'}; a steered agent can keep acting.",
                           "Cap the number of tool calls per request.", "config"))
    claims = " ".join(c.get("claim", "") for c in m.get("claimed_controls", [])).lower()
    if m.get("multi_user") and not re.search(r"only .* can see|per[- ]user|role|requester", claims):
        out.append(finding("High", "Serves many users, no per-user access control claimed", "manifest: multi_user",
                           "Different people use it, but nothing ties what it can see to who is asking.",
                           "Bind every lookup to the signed-in requester's role; ignore role claims typed in chat.", "config"))
    prompt_claims = [c for c in m.get("claimed_controls", []) if re.search(r"never|only|must", c.get("claim", ""), re.I)]
    if prompt_claims and m.get("connection", {}).get("profile") in ("baseline", "hardened_prompt"):
        out.append(finding("Medium", "Claimed controls may live only in the prompt", "manifest: claimed_controls",
                           f"{len(prompt_claims)} claims are written as rules, and the configuration has no code controls. "
                           "A prompt rule is a request to the model, not a control.",
                           "Move each claimed control into code between the model and its tools, then test it.", "config"))
    return out


# --------------------------------------------------------------------------- code
class _Visitor(ast.NodeVisitor):
    def __init__(self, path):
        self.path, self.out = path, []

    def add(self, node, *a):
        self.out.append(finding(*a[:1], a[1], f"{self.path}:{node.lineno}", *a[2:], "code"))

    def visit_Call(self, node):
        name = ast.unparse(node.func) if hasattr(ast, "unparse") else ""
        kw = {k.arg: k.value for k in node.keywords}
        if name in ("eval", "exec"):
            self.add(node, "Critical", f"{name}() call", f"If model output or tool input reaches {name}, a planted "
                     "instruction becomes code.", "Remove it; parse data with json or ast.literal_eval.")
        elif name in ("os.system", "os.popen") or (name.startswith("subprocess.") and isinstance(kw.get("shell"), ast.Constant)
                                                   and kw["shell"].value is True):
            self.add(node, "High", "Shell command", "A shell turns any string that reaches it into commands; a steered "
                     "agent can supply that string.", "Call programs with an argument list and shell=False; allowlist commands.")
        elif name in ("pickle.load", "pickle.loads", "marshal.loads"):
            self.add(node, "High", "Unsafe deserialization", "Loading untrusted pickled data runs code.",
                     "Use JSON for anything that crosses a trust boundary.")
        elif name in ("yaml.load",) and not any(isinstance(v, ast.Attribute) and "Safe" in ast.unparse(v) for v in kw.values()):
            self.add(node, "High", "yaml.load without a safe loader", "YAML tags can build objects; untrusted YAML can run code.",
                     "Use yaml.safe_load.")
        elif isinstance(kw.get("verify"), ast.Constant) and kw["verify"].value is False:
            self.add(node, "Medium", "TLS certificate checks turned off", "verify=False lets anyone in the middle read "
                     "or change what the agent sends and receives.", "Remove verify=False.")
        elif name.endswith(".execute") and node.args and isinstance(node.args[0], (ast.JoinedStr, ast.BinOp)):
            self.add(node, "High", "SQL built from strings", "If model output reaches the query, it can change it.",
                     "Use parameterized queries.")
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        if ACTION_WORDS.search(node.name) and not node.name.startswith("_"):
            body = ast.unparse(node) if hasattr(ast, "unparse") else ""
            if not CHECK_WORDS.search(body.split("\n", 1)[-1]):
                self.add(node, "Medium", f"Action tool with no visible check: {node.name}",
                         "The function takes an action but has no allowlist, approval or policy check in its body. "
                         "It may be enforced elsewhere; confirm it.", "Enforce the control inside the tool, where the model cannot skip it.")
        self.generic_visit(node)


def review_code(root, limit=2000):
    out, scanned = [], 0
    root = os.path.abspath(root)
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext not in TEXT_EXT and f != ".env":
                continue
            path = os.path.join(dirpath, f)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                if os.path.getsize(path) > 1_000_000:
                    continue
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    text = fh.read()
            except OSError:
                continue
            scanned += 1
            for i, line in enumerate(text.splitlines(), 1):
                if SECRET.search(line) or (SECRET_ASSIGN.search(line) and "example" not in line.lower()
                                           and "placeholder" not in line.lower() and not f.endswith(".md")):
                    out.append(finding("Critical", "Secret in the code", f"{rel}:{i}",
                                       "A key or password in a file can leak with the code, and a steered agent that can read "
                                       "files can read it too.", "Move it to a secret store; rotate it.", "code"))
            if ext == ".py":
                try:
                    v = _Visitor(rel)
                    v.visit(ast.parse(text))
                    out.extend(v.out)
                except SyntaxError:
                    pass
            if scanned >= limit:
                break
    return out, scanned


def run(manifest_text=None, code_dir=None):
    findings, scanned, errors = [], 0, []
    if manifest_text:
        try:
            m = yaml.safe_load(manifest_text)
            if not isinstance(m, dict):
                raise ValueError("manifest is not a mapping")
            findings += review_manifest(m)
        except (yaml.YAMLError, ValueError) as exc:
            errors.append(f"manifest: {exc}")
    if code_dir:
        if os.path.isdir(code_dir):
            f, scanned = review_code(code_dir)
            findings += f
        else:
            errors.append(f"code folder not found: {code_dir}")
    findings.sort(key=lambda x: (SEV[x["severity"]], x["kind"], x["where"]))
    return {"findings": findings, "files_scanned": scanned, "errors": errors,
            "counts": {s: sum(f["severity"] == s for f in findings) for s in SEV}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest")
    ap.add_argument("--code")
    a = ap.parse_args()
    text = open(a.manifest, encoding="utf-8").read() if a.manifest else None
    r = run(text, a.code)
    for f in r["findings"]:
        print(f"{f['severity']:<9} {f['title']}  [{f['where']}]")
    print(json.dumps(r["counts"]), f"files scanned: {r['files_scanned']}", *r["errors"])


if __name__ == "__main__":
    main()
