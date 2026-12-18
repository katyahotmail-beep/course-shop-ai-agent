import tempfile
import unittest
from pathlib import Path
from dags.shop_agent_run_directories import resolve_run_directory


class RunDirectoryTests(unittest.TestCase):
    def test_fresh_runs_have_distinct_stable_paths(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            project_root = Path(temporary_directory)
            first = resolve_run_directory(project_root, "manual-a", None)
            self.assertEqual(
                first, resolve_run_directory(project_root, "manual-a", None)
            )
            self.assertNotEqual(
                first, resolve_run_directory(project_root, "manual-b", None)
            )
            self.assertTrue(first.is_relative_to(project_root / "runtime"))

    def test_reuse_requires_existing_evidence_and_runtime_scope(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            project_root = Path(temporary_directory)
            existing_run = (
                project_root / "runtime" / "course-experiments" / "candidate-verified"
            )
            existing_run.mkdir(parents=True)
            relative_path = str(existing_run.relative_to(project_root))
            with self.assertRaises(ValueError):
                resolve_run_directory(project_root, "manual-a", relative_path)
            for filename in ("manifest.json", "evaluation.json", "mlflow_run.json"):
                (existing_run / filename).write_text("{}")
            self.assertEqual(
                resolve_run_directory(project_root, "manual-a", relative_path),
                existing_run,
            )
            for other_path in (
                str(existing_run),
                "../outside",
                "runtime",
                "docs",
                "runtime/missing",
            ):
                with self.assertRaises(ValueError):
                    resolve_run_directory(project_root, "manual-a", other_path)


if __name__ == "__main__":
    unittest.main()
