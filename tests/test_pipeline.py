import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pipeline.lifecycle import prepare, verify_inputs, write, read, publish, update_pointer
from pipeline.gate import demo_evidence


class LifecycleTests(unittest.TestCase):
    def test_prepare_repeat_and_different_profile(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            d = Path(temporary_directory)
            a = prepare(d, "candidate")
            b = prepare(d, "candidate")
            self.assertEqual(a, b)
            self.assertEqual(verify_inputs(d), a["inputs"])
            with self.assertRaises(RuntimeError):
                prepare(d, "baseline")

    def test_publish_refuses_blocked_gate_before_mlflow(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            d = Path(temporary_directory)
            prepare(d, "candidate")
            write(d / "evaluation.json", demo_evidence(True))
            write(d / "validation.json", {"passed": False})
            with self.assertRaisesRegex(RuntimeError, "Publish blocked"):
                publish(d)
            self.assertFalse((d / "published.json").exists())

    def test_pointer_idempotence_and_history(self):
        with (
            tempfile.TemporaryDirectory() as temporary_directory,
            patch("pipeline.lifecycle.RELEASE", Path(temporary_directory)),
        ):
            a = {"release_id": "shop-agent-v1"}
            b = {"release_id": "shop-agent-v2"}
            update_pointer(a)
            update_pointer(b)
            update_pointer(b)
            self.assertEqual(read(Path(temporary_directory) / "active.json"), b)
            self.assertEqual(read(Path(temporary_directory) / "previous.json"), a)
            update_pointer(a)
            self.assertEqual(read(Path(temporary_directory) / "active.json"), a)
            self.assertEqual(read(Path(temporary_directory) / "previous.json"), b)
