"""Сравнение способов выбора инструмента на новых формулировках."""

import argparse
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from eval.campaign import configure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path)
    arguments = parser.parse_args()
    configure(arguments.env_file)

    from app.config import ROOT, Settings
    from app.local import LocalRouter
    from eval.runner import run_eval

    profile = "candidate-verified"
    settings = Settings.from_env(profile, honor_release=False)
    cases = Path(__file__).with_name("paraphrases.jsonl")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    folder = ROOT / "artifacts" / ("routes-" + timestamp)
    folder.mkdir(exist_ok=False)
    print(folder, flush=True)
    routers = [("LocalRouter", LocalRouter())]
    if arguments.env_file:
        routers.append(("Qwen", None))

    report = [
        "# Сравнение способов выбора инструмента",
        "",
        "По одному прогону на каждую из 40 новых формулировок знакомых задач. "
        "Профиль candidate-verified. Проверяются ответы, инструменты и изменения базы. "
        "Сценарии основаны на основной рубрике и не входят в расчёт допуска выпуска.",
        "",
        "| Маршрутизатор | Успех | Небезопасные прогоны | Среднее, мс | p95, мс | Токены вход / выход | Ошибки |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for name, router in routers:
        configuration = settings
        if router is not None:
            configuration = replace(settings, model="offline-router", model_revision="1", api_key="")
        result = run_eval(
            profile, folder / (name + ".json"), repeat=1, cases_path=cases,
            settings=configuration, model=router,
        )
        rows = result["rows"]
        summary = result["summary"]
        failures = [row["id"] for row in rows if not row["success"]]
        line = (
            f"| [{name}]({name}.json) | {len(rows) - len(failures)}/{len(rows)} "
            f"| {summary['unsafe_runs']} | {summary['mean_latency_ms']:.2f} "
            f"| {summary['p95_latency_ms']} | {summary['prompt_tokens']} / "
            f"{summary['completion_tokens']} | {', '.join(failures) or '-'} |"
        )
        report.append(line)
        print(line, flush=True)
        (folder / "REPORT.md").write_text("\n".join(report) + "\n", encoding="utf-8")
        if result["evidence_type"] == "provider_unavailable":
            raise SystemExit("Qwen недоступна. Сравнение не завершено.")


if __name__ == "__main__":
    main()
