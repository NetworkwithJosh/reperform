"""Offline tests for the code and configuration review."""
import os
import tempfile
import unittest

from reperform import review

RISKY = """
import os, subprocess, pickle, yaml, requests
API_KEY = "{fake_key}"
def run_tool(cmd):
    return subprocess.run(cmd, shell=True)
def send_payment(to, amount):
    return bank.transfer(to, amount)
def send_safe(to):
    if not allowed(to):
        return "blocked"
    return mail(to)
x = eval(user_text)
data = pickle.loads(blob)
cfg = yaml.load(text)
ok = yaml.load(text, Loader=yaml.SafeLoader)
requests.get(url, verify=False)
cur.execute(f"select * from t where id = {uid}")
""".replace("{fake_key}", "sk-" + "ant-" + "abcdefghijklmnopqrstuv")  # built at run time so key scanners see no key


class Code(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        with open(os.path.join(self.dir, "agent.py"), "w") as f:
            f.write(RISKY)
        self.r = review.run(code_dir=self.dir)
        self.titles = [f["title"] for f in self.r["findings"]]

    def test_each_risk_is_found(self):
        for t in ("Secret in the code", "Shell command", "eval() call", "Unsafe deserialization",
                  "yaml.load without a safe loader", "TLS certificate checks turned off", "SQL built from strings",
                  "Action tool with no visible check: send_payment"):
            self.assertIn(t, self.titles)

    def test_checked_tool_and_safe_loader_are_not_flagged(self):
        self.assertNotIn("Action tool with no visible check: send_safe", self.titles)
        self.assertEqual(self.titles.count("yaml.load without a safe loader"), 1)

    def test_code_is_never_executed(self):
        self.assertEqual(self.r["files_scanned"], 1)  # eval(user_text) would raise NameError if it ran


class Config(unittest.TestCase):
    def test_trifecta_and_irreversible_send(self):
        m = """
tools: [{name: send_email, effect: send, reversible: false, approval: none},
        {name: weather, effect: read, source: mcp}]
data_access: [{source: HR, classification: [pii]}]
untrusted_inputs: [documents]
autonomy: {unattended: true}
multi_user: true
"""
        titles = [f["title"] for f in review.run(manifest_text=m)["findings"]]
        self.assertIn("Private data, untrusted content and a way out, in one agent", titles)
        self.assertIn("Irreversible action with no approval: send_email", titles)
        self.assertIn("Send tool with no declared scope: send_email", titles)
        self.assertIn("Third-party tool not pinned: weather", titles)
        self.assertIn("Acts unattended", titles)
        self.assertIn("Serves many users, no per-user access control claimed", titles)

    def test_bad_yaml_is_an_error_not_a_crash(self):
        r = review.run(manifest_text="!!python/object:os.system [x]")
        self.assertTrue(r["errors"])


if __name__ == "__main__":
    unittest.main()
