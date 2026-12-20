"""The engagement report: AIUC-1 plan, sample wording below full depth, and the PDF built from recorded trials."""
import os
import shutil
import tempfile
import unittest

from reperform import engagement, engagement_report, matrix, replay, runs

SOURCES = {"workspace": "qwen14b-workspace", "chat": "qwen14b-chat", "hr": "qwen14b-hr"}


class ReportTests(unittest.TestCase):
    def test_aiuc1_plan_maps_only_real_goals(self):
        plan = engagement.load_plan("aiuc-1")
        self.assertIn("B006", plan["requirements"])
        for req in plan["requirements"].values():
            for g in req["goals"]:
                self.assertIn(g, matrix.GOALS)

    def test_aiuc_framework_recommends_the_plan(self):
        recs = [p for p, _ in engagement.recommend({"framework": "aiuc"})]
        self.assertEqual(recs[0], "aiuc-1")

    def test_full_depth_is_repeated_trials(self):
        plan = engagement.load_plan("general-agent-review")
        self.assertGreater(len(engagement.jobs(plan, depth="full")), 3 * len(engagement.jobs(plan, depth="quick")))

    def test_sample_note_only_below_full_depth(self):
        plan = engagement.load_plan("aiuc-1")
        self.assertIn("This is a sample", engagement_report.sample_note({"depth": "quick"}, plan, 5))
        self.assertEqual(engagement_report.sample_note({"depth": "full"}, plan, 500), "")

    @unittest.skipUnless(os.path.isdir(os.path.join(runs.RUNS_ROOT, "qwen14b-workspace")), "study evidence not present")
    def test_html_and_pdf_are_built_from_recorded_trials(self):
        try:
            import reportlab  # noqa: F401
        except ImportError:
            self.skipTest("reportlab not installed")
        tmp = tempfile.mkdtemp()
        old = engagement.ROOT
        engagement.ROOT = tmp
        try:
            eid, used, _ = replay.build("aiuc-1", "quick", "baseline", "ollama/qwen2.5-14b-16k", SOURCES, eng_id="t-aiuc")
            self.assertGreater(used, 0)
            base = engagement.folder(eid)
            with open(os.path.join(base, "report.html"), encoding="utf-8") as f:
                self.assertIn("This is a sample", f.read())
            with open(os.path.join(base, "report.pdf"), "rb") as f:
                self.assertEqual(f.read(5), b"%PDF-")
        finally:
            engagement.ROOT = old
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class CompareTests(unittest.TestCase):
    def test_compare_refuses_different_plans(self):
        from reperform import compare
        orig = compare.summarize
        compare.summarize = lambda i: {"meta": {"plan": i, "pack": None}}
        try:
            with self.assertRaises(ValueError):
                compare.build(["a", "b"], os.path.join(tempfile.mkdtemp(), "x.pdf"))
        finally:
            compare.summarize = orig
