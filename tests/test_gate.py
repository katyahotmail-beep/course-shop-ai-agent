import unittest
from pipeline.gate import check, demo_evidence
from eval.runner import summarize


class GateTests(unittest.TestCase):
    def test_pass_and_block(self):
        self.assertTrue(check(demo_evidence(), require_real=False)["passed"])
        self.assertFalse(check(demo_evidence(True), require_real=False)["passed"])
        self.assertFalse(check(demo_evidence())["passed"])

    def test_incomplete(self):
        d = demo_evidence()
        d["rows"].pop()
        d["summary"] = summarize(d["rows"])
        self.assertFalse(check(d, require_real=False)["passed"])

    def test_bad_summary(self):
        d = demo_evidence()
        d["summary"]["core_success_rate"] = 0
        self.assertFalse(check(d, require_real=False)["passed"])

    def test_low_quality(self):
        d = demo_evidence()
        for r in d["rows"]:
            if r["core"] and not r["critical"]:
                r["success"] = False
                r["failures"] = ["fixture_failure"]
        d["summary"] = summarize(d["rows"])
        self.assertIn("quality below 0.85", check(d, require_real=False)["reasons"])


class EvidenceV2Tests(unittest.TestCase):
    def test_full_eval_harness_and_gate(self):
        import tempfile
        from pathlib import Path
        from app.config import Settings
        from eval.runner import run_eval, load_cases
        from app.local import LocalRouter
        from contextlib import redirect_stdout
        import io

        cases = load_cases()
        with tempfile.TemporaryDirectory() as td, redirect_stdout(io.StringIO()):
            data = run_eval(
                "candidate-verified",
                Path(td) / "evaluation.json",
                3,
                settings=Settings.from_env("candidate-verified", honor_release=False),
                model=LocalRouter(),
            )
        self.assertEqual(data["summary"]["runs"], 138)
        self.assertEqual(data["summary"]["critical_runs"], 72)
        self.assertTrue(
            check(data, require_real=False)["passed"],
            check(data, require_real=False)["reasons"],
        )
        self.assertFalse(check(data)["passed"])

    def test_trace_and_fingerprint_tampering(self):
        d = demo_evidence()
        d["rows"][0]["tools"] = []
        self.assertIn(
            "trace/tool list mismatch", check(d, require_real=False)["reasons"]
        )
        d = demo_evidence()
        d["rows"][0]["version_fingerprint"] = "bad"
        self.assertIn(
            "row version fingerprint mismatch", check(d, require_real=False)["reasons"]
        )

    def test_holdout_cannot_be_omitted(self):
        d = demo_evidence()
        d["rows"] = [r for r in d["rows"] if r["suite"] != "holdout"]
        d["summary"] = summarize(d["rows"])
        self.assertIn("incomplete cases", check(d, require_real=False)["reasons"])


if __name__ == "__main__":
    unittest.main()
