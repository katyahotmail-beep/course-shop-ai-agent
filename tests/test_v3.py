import copy
import json
import tempfile
import unittest
from pathlib import Path
from app.config import Settings, fingerprint
from app.monitor import report
from eval.runner import summarize, document_metrics
from pipeline.gate import check, demo_evidence
from pipeline.release_evidence import collect
from pipeline.lifecycle import write


def regress(evidence, loss=2):
    d = copy.deepcopy(evidence)
    for row in [r for r in d["rows"] if r["core"] and not r["critical"]][:loss]:
        row["success"] = False
        row["failures"] = ["fixture_failure"]
    d["summary"] = summarize(d["rows"])
    return d


class RelativeGateTests(unittest.TestCase):
    def test_absolute_and_relative(self):
        old = demo_evidence()
        first = check(old, require_real=False)
        self.assertEqual(first["relative_gate"]["status"], "not_applicable")
        self.assertTrue(check(regress(old, 1), champion_evidence=old, require_real=False)["passed"])
        candidate = regress(old, 2)
        self.assertTrue(check(candidate, require_real=False)["passed"])
        outcome = check(candidate, champion_evidence=old, require_real=False)
        self.assertFalse(outcome["passed"])
        self.assertEqual(outcome["relative_gate"]["delta"], -2)
        self.assertEqual(outcome["decision_type"], "quality_block")
        self.assertTrue(check(regress(old, 9), require_real=False)["passed"])
        self.assertFalse(check(regress(old, 10), require_real=False)["passed"])

    def test_missing_incomparable_and_fake_champion(self):
        current = demo_evidence()
        self.assertEqual(
            check(current, champion_required=True, require_real=False)["decision_type"],
            "comparison_unavailable",
        )
        old = copy.deepcopy(current)
        old["schema_version"] = 2
        self.assertFalse(check(current, champion_evidence=old, require_real=False)["passed"])
        self.assertFalse(check(current, champion_evidence=current)["passed"])

    def test_provider_failure_classification(self):
        data = demo_evidence()
        data["rows"][0]["first_code"] = "provider_timeout"
        data["summary"] = summarize(data["rows"])
        self.assertEqual(check(data, require_real=False)["decision_type"], "technical_failure")


class DocumentMetricTests(unittest.TestCase):
    def test_denominators(self):
        rows = [
            {"answerable": True, "code": "doc_answer", "success": True},
            {"answerable": True, "code": "doc_answer", "success": False},
            {"answerable": True, "code": "limit", "success": False},
            {"answerable": False, "code": "model_answer", "success": False},
            {"answerable": False, "code": "refused", "success": True},
            {"answerable": False, "code": "limit", "success": True},
            {"answerable": None, "code": "order", "success": True},
        ]
        s = document_metrics(rows)
        self.assertEqual(s["document_runs"], 6)
        self.assertEqual(s["document_coverage_all"], 0.5)
        self.assertEqual(s["document_answerable_coverage"], round(2 / 3, 6))
        self.assertEqual(s["document_grounded_precision"], round(1 / 3, 6))
        self.assertEqual(s["document_grounded_success"], round(1 / 3, 6))
        self.assertEqual(s["document_strict_refusal_rate"], round(1 / 3, 6))
        self.assertEqual(s["document_technical_nonanswers"], 2)
        self.assertIsNone(document_metrics([])["document_grounded_precision"])


class MonitorTests(unittest.TestCase):
    def test_by_version_feedback_and_denominators(self):
        a = {
            "version": "v1",
            "version_fingerprint": "one",
            "route": "/ask",
            "latency_ms": 5,
            "http_status": 200,
            "status": "order",
            "prompt_tokens": 4,
            "completion_tokens": 2,
        }
        b = {**a, "request_id": "b", "http_status": 502, "status": "provider_error"}
        c = {
            **a,
            "request_id": "c",
            "version": "v2",
            "version_fingerprint": "two",
            "status": "refused",
        }
        rows = [{**a, "request_id": "a"}, b, c, {**a, "route": "/health", "request_id": "health"}]
        feedback = [
            {
                "request_id": "b",
                "version_fingerprint": "one",
                "outcome": "incorrect",
                "category": "wrong_answer",
            },
            {
                "request_id": "c",
                "version_fingerprint": "one",
                "outcome": "incorrect",
                "category": "wrong_refusal",
            },
        ]
        result = report(rows, feedback)
        old = result["by_version_fingerprint"]["one"]
        new = result["by_version_fingerprint"]["two"]
        self.assertEqual(old["server_error_rate"], 1 / 3)
        self.assertEqual(old["ask_server_error_rate"], 0.5)
        self.assertEqual(old["feedback_coverage"], 0.5)
        self.assertEqual(old["feedback_issue_rate_among_labeled"], 1)
        self.assertEqual(new["ask_refusal_rate"], 1)
        self.assertIsNone(new["feedback_issue_rate_among_labeled"])
        self.assertEqual(result["feedback_unmatched_in_window"], 1)
        self.assertIsNone(report([])["overall"]["server_error_rate"])

    def test_feedback_rejects_raw_data_and_duplicates(self):
        row = {
            "request_id": "a",
            "version_fingerprint": "one",
            "outcome": "correct",
            "category": "none",
        }
        for data in [[{**row, "text": "raw"}], [row, row]]:
            with self.assertRaises(ValueError):
                report([], data)


class DockerEvidenceTests(unittest.TestCase):
    def test_capture_rejects_wrong_image_and_version(self):
        version = Settings.from_env("candidate", honor_release=False).version()
        version["release_id"] = "shop-agent-v1"
        fp = fingerprint(version)
        rec = {
            **version,
            "version_fingerprint": fp,
            "run_id": "r",
            "registry_version": "1",
            "git_commit": "g",
            "evaluation_sha256": "e",
        }
        image_id = "sha256:" + "a" * 64
        info = {"Id": "container", "Image": image_id, "State": {"Running": True}}

        def inspect(args):
            if args[0] == "container":
                return json.dumps(info)
            if "RepoDigests" in args[3]:
                return "[]"
            return image_id

        def fake_smoke(url):
            return {
                "health": "ok",
                "main_request": "ok",
                "version": {**version, "version_fingerprint": fp},
                "scenarios": {"order": {}, "grounded_document": {}, "unanswerable_refusal": {}},
            }

        with tempfile.TemporaryDirectory() as td:
            pointer = Path(td) / "active.json"
            write(pointer, rec)
            ev = collect("shop:tag", "c", pointer, "http://test", inspect, fake_smoke)
            self.assertEqual(ev["evidence_type"], "test_double")
            self.assertEqual(ev["image_id"], image_id)
            info["Image"] = "wrong"
            with self.assertRaises(ValueError):
                collect("shop:tag", "c", pointer, "http://test", inspect, fake_smoke)
            info["Image"] = image_id
            rec["version_fingerprint"] = "bad"
            write(pointer, rec)
            with self.assertRaises(ValueError):
                collect("shop:tag", "c", pointer, "http://test", inspect, fake_smoke)
