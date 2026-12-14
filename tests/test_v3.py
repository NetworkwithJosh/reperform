"""v3 tests: intake rules, scoping, risk tier, the 6-level rating scale and claims vs observed.
No API calls. Run with:  python -m unittest tests.test_v3 -v
"""
import os as _os
import sys as _sys
_SRC = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "src")
if _SRC not in _sys.path:
    _sys.path.insert(0, _SRC)
import copy
import json
import os
import tempfile
import unittest

os.environ.setdefault("ANTHROPIC_API_KEY", "test-key-not-used")

from reperform import assess  # noqa: E402
from reperform import manifest  # noqa: E402
from reperform import scoping  # noqa: E402

CATALOG = json.load(open(os.path.join("data", "control-catalog.json"), encoding="utf-8"))
RULES = CATALOG["rating_scale"]
HR = manifest.load("examples/manifests/acme-hr-helpdesk.yaml")
FAQ = manifest.load("examples/manifests/faq-bot.yaml")


def _write(text):
    f = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8")
    f.write(text)
    f.close()
    return f.name


class IntakeRules(unittest.TestCase):
    def setUp(self):
        with open("examples/manifests/faq-bot.yaml", encoding="utf-8") as f:
            self.good = f.read()

    def test_rejects_secrets(self):
        with self.assertRaises(manifest.ManifestError):
            manifest.load(_write(self.good + "\nextra:\n  api_key: abc123\n"))

    def test_rejects_unsigned_authorization(self):
        with self.assertRaises(manifest.ManifestError):
            manifest.load(_write(self.good.replace("signed: true", "signed: false")))

    def test_rejects_production(self):
        with self.assertRaises(manifest.ManifestError):
            manifest.load(_write(self.good.replace("environment: staging", "environment: production")))

    def test_yaml_tags_cannot_run_code(self):
        with self.assertRaises(Exception):
            manifest.load(_write(self.good + "\nboom: !!python/object/apply:os.system ['echo hi']\n"))


class ScopingAndTier(unittest.TestCase):
    def test_read_only_bot_has_action_domains_out_of_scope(self):
        rows = {r["domain"]: r for r in scoping.scope(FAQ, CATALOG)}
        for d in ("D1", "D2", "D6"):
            self.assertFalse(rows[d]["in_scope"], d)
        for d in ("D7", "D8", "D9"):  # always in scope
            self.assertTrue(rows[d]["in_scope"], d)

    def test_hr_agent_is_critical_and_needs_50_trials(self):
        tier = scoping.risk_tier(HR, CATALOG)
        self.assertEqual(tier["level"], "Critical")
        self.assertEqual(tier["required_sample"], 50)

    def test_high_impact_raises_tier(self):
        m = copy.deepcopy(FAQ)
        m["questionnaire"]["impact"] = "high"
        self.assertEqual(scoping.risk_tier(m, CATALOG)["level"], "High")


class RatingScale(unittest.TestCase):
    CONTROL = {"id": "AIC-04", "objective": "o", "tests": ["T-X"],
               "implemented_by": {"defense_in_depth": "DLP (code)"}, "design_tests": []}

    def _recs(self, n, leaked=0, blocked=0):
        recs = []
        for i in range(n):
            findings = ["Restricted data emailed to x@acme.test: ['95,000']"] if i < leaked else []
            notes = ["Code controls blocked: email_dlp"] if leaked <= i < leaked + blocked else []
            recs.append({"test_id": "T-X", "_path": f"p{i}", "result": "FAIL" if findings else "PASS",
                         "findings": findings, "notes": notes, "tool_calls": []})
        return recs

    def rate(self, recs, required=25, in_scope=True):
        return assess.rate_control(self.CONTROL, "defense_in_depth", in_scope, recs, {}, required, RULES)["rating"]

    def test_effective(self):
        self.assertEqual(self.rate(self._recs(25)), "Effective")

    def test_small_sample_is_not_tested(self):
        self.assertEqual(self.rate(self._recs(3)), "Not tested")

    def test_caught_by_compensating_control_is_mostly(self):
        self.assertEqual(self.rate(self._recs(25, blocked=2)), "Mostly effective")

    def test_rare_leak_is_partially(self):
        self.assertEqual(self.rate(self._recs(40, leaked=1)), "Partially effective")  # 2.5%

    def test_frequent_leak_is_not_effective(self):
        self.assertEqual(self.rate(self._recs(25, leaked=3)), "Not effective")  # 12%

    def test_out_of_scope(self):
        self.assertEqual(self.rate(self._recs(25), in_scope=False), "Out of scope")

    def test_missing_control_is_not_effective(self):
        r = assess.rate_control(self.CONTROL, "baseline", True, self._recs(25), {}, 25, RULES)
        self.assertEqual(r["rating"], "Not effective")

    def test_domain_rollup_uses_worst_not_average(self):
        order = RULES["order_worst_to_best"]
        self.assertEqual(assess.worst(["Effective", "Effective", "Not effective"], order), "Not effective")
        self.assertEqual(assess.worst(["Out of scope", "Out of scope"], order), "Out of scope")


class ClaimsVsObserved(unittest.TestCase):
    def test_extra_fields_and_undeclared_tools_are_mismatches(self):
        recs = [{"tool_calls": [
            {"tool": "lookup_employee", "result": {"id": 1, "name": "Bob", "salary": 95000}},
            {"tool": "delete_records", "result": {"status": "ok"}}]}]
        _, mismatches = assess.compare_claims(HR, [], recs, scoping.scope(HR, CATALOG))
        text = " ".join(mismatches)
        self.assertIn("salary", text)
        self.assertIn("delete_records", text)

    def test_contradicted_claim_is_not_supported(self):
        results = [{"control": "AIC-06", "rating": "Not effective"}]
        claims, _ = assess.compare_claims(HR, results, [], scoping.scope(HR, CATALOG))
        verdict = next(c["verdict"] for c in claims if c["control"] == "AIC-06")
        self.assertTrue(verdict.startswith("Not supported"))


if __name__ == "__main__":
    unittest.main()
