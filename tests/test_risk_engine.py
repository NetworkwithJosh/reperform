import unittest

from aegis.risk_engine import (
    RiskFactors,
    assess_risk,
    classify_risk,
)


class TestRiskEngine(unittest.TestCase):

    def test_high_risk(self):
        factors = RiskFactors(
            sensitive_data=True,
            autonomous=False,
            external_access=True
        )

        result = assess_risk(factors)

        self.assertEqual(result.score, 7)
        self.assertEqual(result.level, "High")

    def test_critical_risk(self):
        factors = RiskFactors(
            sensitive_data=True,
            autonomous=True,
            external_access=True
        )

        result = assess_risk(factors)

        self.assertEqual(result.score, 10)
        self.assertEqual(result.level, "Critical")

    def test_zero_risk_factors(self):
        factors = RiskFactors(
            sensitive_data=False,
            autonomous=False,
            external_access=False
        )

        result = assess_risk(factors)

        self.assertEqual(result.score, 0)
        self.assertEqual(result.level, "Negligible")

    def test_invalid_score(self):
        with self.assertRaises(ValueError):
            classify_risk(15)

    def test_invalid_factor(self):
        factors = RiskFactors(
            sensitive_data="yes",
            autonomous=False,
            external_access=False
        )

        with self.assertRaises(TypeError):
            assess_risk(factors)
    
    def test_report_consistency(self):
        import json
        import subprocess
        import sys
        from pathlib import Path

        project_root = Path(__file__).resolve().parents[1]

        subprocess.run(
            [sys.executable, "main.py"],
            cwd=project_root,
            check=True,
            capture_output=True,
            text=True
        )

        report_path = project_root / "reports" / "risk_report.json"

        with open(report_path, "r", encoding="utf-8") as file:
            report = json.load(file)

        self.assertEqual(
            report["total_agents"],
            len(report["assessments"])
        )

        high_critical_count = sum(
            1 for agent in report["assessments"]
            if agent["risk_level"] in ["High", "Critical"]
        )

        self.assertEqual(
            report["high_critical_agents"],
            high_critical_count
        )