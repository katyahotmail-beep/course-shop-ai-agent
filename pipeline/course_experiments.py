"""Evaluate agent profiles on the same cases and compare their recorded runs."""

from __future__ import annotations

import argparse
import itertools
from pathlib import Path

from eval.compare import write_comparison_report
from . import lifecycle

AVAILABLE_PROFILES = (
    "baseline",
    "candidate",
    "candidate-verified",
)


def run_course_experiments(run_directory: Path, profile_names: list[str]):
    """Evaluate and validate; never select or publish a model behind the user's back."""
    if len(profile_names) < 2 or len(set(profile_names)) != len(profile_names):
        raise ValueError("Select at least two distinct profiles")
    if any(profile_name not in AVAILABLE_PROFILES for profile_name in profile_names):
        raise ValueError("Unknown profile")
    run_directory = Path(run_directory).resolve()
    run_directory.mkdir(parents=True, exist_ok=True)
    campaign = {
        "evaluation_schema": 5,
        "profiles": profile_names,
        "runs": {},
        "comparisons": [],
        "published_by_this_command": False,
        "completed": False,
    }
    summary_file = run_directory / "course_runs.json"
    lifecycle.write(summary_file, campaign)
    for profile_name in profile_names:
        profile_directory = run_directory / profile_name
        lifecycle.prepare(profile_directory, profile_name)
        tracking_run_id = lifecycle.evaluate(profile_directory)
        validation = lifecycle.validate(profile_directory)
        evaluation = lifecycle.read(profile_directory / "evaluation.json")
        campaign["runs"][profile_name] = {
            "run_id": tracking_run_id,
            "evaluation_file": str(
                (profile_directory / "evaluation.json").relative_to(run_directory)
            ),
            "validation_file": str(
                (profile_directory / "validation.json").relative_to(run_directory)
            ),
            "error_catalogue_file": str(
                (profile_directory / "error_catalogue.json").relative_to(run_directory)
            ),
            "evidence_type": evaluation["evidence_type"],
            "summary": evaluation["summary"],
            "passed": validation["passed"],
            "decision_type": validation["decision_type"],
            "reasons": validation["reasons"],
        }
        lifecycle.write(summary_file, campaign)
        print(
            f"{profile_name}: {validation['decision_type']} - MLflow run {tracking_run_id}",
            flush=True,
        )
        if validation["decision_type"] in {
            "technical_failure",
            "invalid_evidence",
            "comparison_unavailable",
        }:
            print(
                "Campaign stopped; repair the problem and use a new directory rather than overwriting evidence."
            )
            return campaign
    # Every pair uses the exact same evidence files already registered with MLflow.
    for first_profile, second_profile in itertools.combinations(profile_names, 2):
        comparison_file = (
            run_directory / "comparisons" / f"{first_profile}_vs_{second_profile}.md"
        )
        write_comparison_report(
            run_directory / first_profile / "evaluation.json",
            run_directory / second_profile / "evaluation.json",
            comparison_file,
        )
        campaign["comparisons"].append(str(comparison_file.relative_to(run_directory)))
    campaign["completed"] = True
    campaign["qualified_profiles"] = [
        name for name, record in campaign["runs"].items() if record["passed"]
    ]
    lifecycle.write(summary_file, campaign)
    return campaign


def main():
    parser = argparse.ArgumentParser(
        description="Сравнение профилей агента на одном наборе сценариев с Qwen и MLflow"
    )
    parser.add_argument(
        "--run-directory", type=Path, default=Path("runtime/course-experiments")
    )
    parser.add_argument(
        "--profiles",
        nargs="+",
        choices=AVAILABLE_PROFILES,
        default=["baseline", "candidate", "candidate-verified"],
    )
    arguments = parser.parse_args()
    try:
        campaign = run_course_experiments(arguments.run_directory, arguments.profiles)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print("Campaign failed:", str(error))
        return 2
    print("Reports:", arguments.run_directory / "course_runs.json")
    if campaign["completed"]:
        print(
            "Qualified candidates:", ", ".join(campaign["qualified_profiles"]) or "none"
        )
        print(
            "No release published. Review the comparison and choose a qualified version."
        )
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
