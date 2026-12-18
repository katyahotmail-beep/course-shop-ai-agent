import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import Settings
from pipeline import course_experiments, lifecycle
from pipeline.gate import check, demo_evidence


class SharedCourseExperimentsTests(unittest.TestCase):
    def test_comparisons_share_evidence_and_do_not_publish(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            run_directory = Path(temporary_directory)

            def prepare_fixture(profile_directory, profile_name):
                profile_directory.mkdir(parents=True, exist_ok=True)
                lifecycle.write(
                    profile_directory / "evaluation.json",
                    demo_evidence(
                        version=Settings.from_env(
                            profile_name, honor_release=False
                        ).version()
                    ),
                )
                lifecycle.write(
                    profile_directory / "error_catalogue.json",
                    {"evidence_type": "test_double"},
                )

            def validate_fixture(profile_directory):
                evidence = lifecycle.read(profile_directory / "evaluation.json")
                decision = check(evidence, require_real=False)
                lifecycle.write(profile_directory / "validation.json", decision)
                return decision

            with patch.object(
                lifecycle, "prepare", side_effect=prepare_fixture
            ), patch.object(
                lifecycle,
                "evaluate",
                side_effect=lambda directory: "fixture-" + directory.name,
            ), patch.object(
                lifecycle, "validate", side_effect=validate_fixture
            ), patch.object(
                lifecycle, "publish"
            ) as publish:
                campaign = course_experiments.run_course_experiments(
                    run_directory, ["baseline", "candidate", "candidate-verified"]
                )
            publish.assert_not_called()
            self.assertTrue(campaign["completed"])
            self.assertEqual(len(campaign["comparisons"]), 3)
            self.assertTrue(
                (
                    run_directory / "comparisons" / "candidate_vs_candidate-verified.md"
                ).exists()
            )
            self.assertEqual(
                set(campaign["runs"]), {"baseline", "candidate", "candidate-verified"}
            )
            self.assertFalse(campaign["published_by_this_command"])


if __name__ == "__main__":
    unittest.main()
