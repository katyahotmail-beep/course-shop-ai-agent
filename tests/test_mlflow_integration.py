import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pipeline import lifecycle as lc
from pipeline.gate import demo_evidence, check


@unittest.skipUnless(
    os.environ.get("RUN_MLFLOW_INTEGRATION") == "1",
    "optional MLflow integration; install requirements-ops.txt",
)
class MLflowIntegrationTests(unittest.TestCase):
    def test_real_tracking_registry_with_isolated_test_fixture(self):
        # В Windows перед удалением временной базы нужно закрыть все подключения SQLite.
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [sys.executable, "-m", "tests.test_mlflow_integration", directory],
                cwd=Path(__file__).resolve().parents[1],
                check=True,
            )

    def _check_registry(self, root):
        import mlflow
        from mlflow.tracking import MlflowClient

        uri = f"sqlite:///{root / 'mlflow.sqlite'}"
        with (
            patch.dict(os.environ, {"MLFLOW_TRACKING_URI": uri, "MLFLOW_REGISTRY_URI": uri}),
            patch.object(lc, "RELEASE", root / "release"),
        ):
            mlflow.set_tracking_uri(uri)
            mlflow.set_registry_uri(uri)
            mlflow.create_experiment(lc.EXPERIMENT, artifact_location=(root / "artifacts").as_uri())

            def fake_eval(profile, output, repeat):
                evidence = demo_evidence(version=lc.lineage(profile)["version"])
                evidence.update(profile=profile, version=lc.lineage(profile)["version"])
                lc.write(output, evidence)

            run_dir = root / "run"
            lc.prepare(run_dir, "candidate")
            with patch.object(lc, "run_eval", fake_eval):
                rid = lc.evaluate(run_dir)
                self.assertEqual(lc.evaluate(run_dir), rid)
            self.assertFalse(lc.validate(run_dir)["passed"])
            with self.assertRaises(RuntimeError):
                lc.publish(run_dir)
            with patch.object(
                lc, "check", side_effect=lambda e, **kw: check(e, require_real=False, **kw)
            ):
                g = lc.validate(run_dir)
                self.assertTrue(g["passed"], g)
                rec = lc.publish(run_dir)
                self.assertEqual(rec["run_id"], rid)
                self.assertEqual(lc.publish(run_dir), rec)
            client = MlflowClient()
            self.assertEqual(client.get_model_version_by_alias(lc.REGISTRY, "champion").run_id, rid)
            self.assertEqual(lc.read(root / "release" / "active.json"), rec)
            wrapper = mlflow.pyfunc.load_model(f"models:/{lc.REGISTRY}/{rec['registry_version']}")
            self.assertIsNotNone(wrapper)
            import pandas as pd
            from app.local import LocalRouter

            with patch("app.provider.QwenClient", return_value=LocalRouter()):
                prediction = wrapper.predict(
                    pd.DataFrame({"text": ["anna.belova@example.com Статус A-107?"]})
                )
                self.assertEqual(prediction.iloc[0]["code"], "order")
            from tests.test_v3 import regress

            blocked = root / "regressed"
            lc.prepare(blocked, "baseline")

            def weak_eval(profile, output, repeat):
                lc.write(output, regress(demo_evidence(version=lc.lineage(profile)["version"]), 2))

            with patch.object(lc, "run_eval", weak_eval):
                lc.evaluate(blocked)
            with patch.object(
                lc, "check", side_effect=lambda e, **kw: check(e, require_real=False, **kw)
            ):
                g = lc.validate(blocked)
                self.assertFalse(g["passed"], g)
                self.assertEqual(g["relative_gate"]["status"], "block", g)
                self.assertEqual(g["champion_reference"]["run_id"], rid)
                with self.assertRaises(RuntimeError):
                    lc.publish(blocked)
            self.assertEqual(client.get_model_version_by_alias(lc.REGISTRY, "champion").run_id, rid)
            d2 = root / "run2"
            lc.prepare(d2, "candidate-verified")
            with patch.object(lc, "run_eval", fake_eval):
                rid2 = lc.evaluate(d2)
            with patch.object(
                lc, "check", side_effect=lambda e, **kw: check(e, require_real=False, **kw)
            ):
                g = lc.validate(d2)
                self.assertTrue(g["passed"], g)
                self.assertEqual(g["relative_gate"]["status"], "pass")
                rec2 = lc.publish(d2)
                self.assertEqual(lc.publish(run_dir), rec)
                self.assertEqual(lc.read(root / "release" / "active.json"), rec2)
            self.assertNotEqual(rec2["release_id"], rec["release_id"])
            self.assertEqual(
                client.get_model_version_by_alias(lc.REGISTRY, "champion").run_id, rid2
            )
            self.assertEqual(lc.rollback(rec["release_id"]), rec)
            self.assertEqual(client.get_model_version_by_alias(lc.REGISTRY, "champion").run_id, rid)
            from app.config import Settings
            from app.main import create_app
            from fastapi.testclient import TestClient

            config = {
                "USE_PUBLISHED_RELEASE": "1",
                "RELEASE_POINTER": str(root / "release" / "active.json"),
                "SHOP_DB": str(root / "serve.sqlite"),
                "TRACE_FILE": str(root / "trace.jsonl"),
                "QWEN_MODEL": rec["model"],
                "QWEN_MODEL_REVISION": rec["model_revision"],
                "QWEN_TEMPERATURE": str(rec["generation"]["temperature"]),
                "QWEN_MAX_TOKENS": str(rec["generation"]["max_tokens"]),
                "QWEN_TIMEOUT": str(rec["generation"]["timeout"]),
            }
            with patch.dict(os.environ, config):
                s = Settings.from_env()
                with TestClient(create_app(s, LocalRouter())) as api:
                    v = api.get("/version").json()
                    self.assertEqual(v["release_id"], rec["release_id"])
                    self.assertEqual(v["version_fingerprint"], rec["version_fingerprint"])
                    r = api.post("/ask", json={"text": "anna.belova@example.com Статус A-107?"})
                    self.assertEqual(r.json()["version_fingerprint"], rec["version_fingerprint"])
                    self.assertEqual(r.json()["code"], "order")
                    from pipeline.trace_audit import trace_audit

                    audit = trace_audit(
                        r.json()["request_id"], root / "trace.jsonl", root / "release", client
                    )
                    self.assertEqual(audit["release"]["run_id"], rid)
                    self.assertEqual(audit["release"]["git_commit"], rec["git_commit"])
                    self.assertEqual(audit["evaluation"]["evidence_type"], "test_double")
                    self.assertTrue((run_dir / "error_catalogue.json").exists())


if __name__ == "__main__":
    if len(sys.argv) != 2 or os.environ.get("RUN_MLFLOW_INTEGRATION") != "1":
        raise SystemExit("Run via unittest with RUN_MLFLOW_INTEGRATION=1")
    MLflowIntegrationTests()._check_registry(Path(sys.argv[1]))
