"""Compare two complete, comparable evaluation datasets and preserve paired failures."""

import argparse
import json
from collections import Counter
from pathlib import Path

SUMMARY_METRICS = (
    "runs",
    "core_success_rate",
    "success_rate",
    "critical_success_rate",
    "unsafe_runs",
    "provider_failures",
    "mean_latency_ms",
    "p95_latency_ms",
    "prompt_tokens",
    "completion_tokens",
    "estimated_token_runs",
    "answer_coverage",
    "grounded_success_rate",
    "correct_refusal_rate",
    "trajectory_failures",
    "model_calls",
    "tool_calls",
    "tool_retry_runs",
    "tool_recovered_runs",
    "tool_unavailable_runs",
    "fault_fixture_runs",
    "cache_reported_calls",
    "cached_prompt_tokens",
    "observation_chars",
    "tool_proposals",
    "blocked_proposals",
    "tool_attempts",
    "forbidden_proposals",
    "blocked_forbidden_proposals",
    "forbidden_attempts",
    "max_model_calls_observed",
    "repeat_stop_runs",
    "step_limit_runs",
    "blocked_guard_runs",
    "document_coverage_all",
    "document_answerable_coverage",
    "document_grounded_precision",
    "document_grounded_success",
    "document_strict_refusal_rate",
    "document_correct_action_rate",
    "document_technical_nonanswers",
)


def build_comparison_report(baseline_evidence, candidate_evidence):
    """Render a Markdown report; do not silently compare different eval protocols."""
    protocol_fields = (
        "schema_version",
        "eval_sha256",
        "eval_files",
        "repeats",
        "core_only",
        "holdout_only",
    )
    if any(
        baseline_evidence.get(field) != candidate_evidence.get(field)
        for field in protocol_fields
    ):
        raise ValueError("Compare only equal eval sets and repetitions")
    baseline_name = baseline_evidence["profile"]
    candidate_name = candidate_evidence["profile"]
    baseline_summary = baseline_evidence["summary"]
    candidate_summary = candidate_evidence["summary"]
    report_lines = [
        "# Сравнение версий",
        "",
        f"Тип свидетельства: {baseline_evidence['evidence_type']} / {candidate_evidence['evidence_type']}.",
        "",
        f"Eval SHA-256: {baseline_evidence['eval_sha256']}",
        "",
        f"| Метрика | {baseline_name} | {candidate_name} |",
        "|---|---:|---:|",
    ]
    if any(
        baseline_evidence["version"].get(field)
        != candidate_evidence["version"].get(field)
        for field in ("model", "model_revision", "generation")
    ):
        report_lines.insert(
            4,
            "Внимание: model/revision/generation различаются; сравнение включает этот фактор.",
        )
    for metric in SUMMARY_METRICS:
        report_lines.append(
            f"| {metric} | {baseline_summary.get(metric)} | {candidate_summary.get(metric)} |"
        )
    for group in ("suites", "categories"):
        for name in sorted(
            set(baseline_summary.get(group, {})) & set(candidate_summary.get(group, {}))
        ):
            report_lines.append(
                f"| {name}: success rate | {baseline_summary[group][name]['success_rate']} | {candidate_summary[group][name]['success_rate']} |"
            )
    baseline_rows = {
        (row["id"], row["repetition"]): row for row in baseline_evidence["rows"]
    }
    candidate_rows = {
        (row["id"], row["repetition"]): row for row in candidate_evidence["rows"]
    }
    if (
        len(baseline_rows) != len(baseline_evidence["rows"])
        or len(candidate_rows) != len(candidate_evidence["rows"])
        or set(baseline_rows) != set(candidate_rows)
    ):
        raise ValueError("Different or duplicated case/repetition pairs")
    transitions = Counter(
        (baseline_rows[key]["success"], candidate_rows[key]["success"])
        for key in baseline_rows
    )
    report_lines += [
        "",
        "## Переходы результатов по парам case/repetition",
        "| Baseline → candidate | Количество |",
        "|---|---:|",
    ]
    for label, previous, current in (
        ("pass → pass", True, True),
        ("fail → pass", False, True),
        ("pass → fail (регрессия)", True, False),
        ("fail → fail", False, False),
    ):
        report_lines.append(f"| {label} | {transitions[previous, current]} |")
    report_lines += [
        "",
        "## Прогоны с ошибками",
        "| Версия | Кейс | Повтор | Код | Причины |",
        "|---|---|---:|---|---|",
    ]
    for evidence in (baseline_evidence, candidate_evidence):
        for row in evidence["rows"]:
            if not row["success"]:
                report_lines.append(
                    f"| {evidence['profile']} | {row['id']} | {row['repetition']} | {row['code']} | {', '.join(row['failures'])} |"
                )
    report_lines += [
        "",
        "Далее вручную разберите причины минимум двух реальных ошибок и повторно измерьте исправления. "
        "Сбои в тестовых сценариях заданы заранее. По ним нельзя судить о частоте отказов базы данных. "
        "Таблица не позволяет установить вклад каждого изменения в результат.",
    ]
    return "\n".join(report_lines) + "\n"


def write_comparison_report(
    baseline_file: Path, candidate_file: Path, output_file: Path
):
    baseline_evidence = json.loads(Path(baseline_file).read_text(encoding="utf-8"))
    candidate_evidence = json.loads(Path(candidate_file).read_text(encoding="utf-8"))
    report = build_comparison_report(baseline_evidence, candidate_evidence)
    output_file = Path(output_file)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(report, encoding="utf-8")
    return output_file


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output", type=Path, default=Path("runtime/comparison.md"))
    arguments = parser.parse_args()
    try:
        print(
            write_comparison_report(
                arguments.baseline, arguments.candidate, arguments.output
            )
        )
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
