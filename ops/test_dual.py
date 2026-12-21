from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import os

import dual
from ops import verify, orchestrate as ops
from pipeline.lifecycle import read, write
from app.config import ROOT, source_hash
from pipeline.gate import check


class DualTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.offline = ROOT / "artifacts/offline"

    def test_hash_and_rejection(self):
        for profile in verify.PROFILES:
            data = read(self.offline / (profile + ".json"))
            self.assertEqual(source_hash(), data["version"]["source_hash"])
            self.assertFalse(check(data)["passed"])
            self.assertEqual(check(data, require_real=False)["passed"], profile != "baseline")
        with self.assertRaises(ValueError):
            verify.load(self.offline)

    def test_changed_source(self):
        with patch.object(verify, "source_hash", return_value="new-source"):
            with self.assertRaisesRegex(ValueError, "изменился"):
                with patch.object(
                    verify.json,
                    "loads",
                    return_value={
                        "version": {"source_hash": "old-source"},
                        "profile": "baseline",
                        "evidence_type": "real_local_qwen",
                    },
                ):
                    verify.load(self.offline)

    def test_no_secrets_in_airflow(self):
        with (
            patch.dict(os.environ, {"QWEN_API_KEY": "private", "QWEN_BASE_URL": "private"}),
            patch.object(dual, "docker") as call,
        ):
            dual.launch(
                dict(volume="v", input="artifacts/offline", commit="abc", ops="test"), "run"
            )
            args = call.call_args.args
            self.assertNotIn("private", args)
            self.assertNotIn("QWEN_API_KEY", args)
            self.assertNotIn("QWEN_BASE_URL", args)
            self.assertIn("none", args)

    def test_dag_status_contract(self):
        with patch.object(ops, "EXPORT", self.folder), patch.object(ops.subprocess, "run"):
            f = self.folder / "blocked.json"
            record = dict(
                state="failed",
                tasks=dict(
                    prepare="success",
                    evaluate="success",
                    validate="failed",
                    publish="upstream_failed",
                ),
            )
            write(f, record)
            self.assertEqual(ops.run_dag("baseline", "blocked", False), record)
            record["tasks"]["publish"] = "success"
            write(f, record)
            with self.assertRaises(RuntimeError):
                ops.run_dag("baseline", "blocked", False)

    def test_rollback_restored_on_smoke_error(self):
        active = {"release_id": "v2"}
        prev = {"release_id": "v1"}
        write(self.folder / "summary.json", dict(active=active, releases=[prev, active]))
        with (
            patch.object(dual, "launch") as launch,
            patch.object(dual, "smoke", side_effect=[None, ValueError()]),
        ):
            with self.assertRaises(ValueError):
                dual.deploy(dict(output=str(self.folder)))
            self.assertEqual([x.args[-1] for x in launch.call_args_list], ["v2", "v1", "v2"])

    def test_monitor_and_version(self):
        from fastapi.testclient import TestClient
        from app.demo_service import create_demo_app
        from app.smoke import smoke

        api = TestClient(create_demo_app())
        with patch("app.smoke.httpx.Client", return_value=api):
            self.assertEqual(smoke("http://testserver")["main_request"], "ok")
