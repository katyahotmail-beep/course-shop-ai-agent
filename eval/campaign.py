import argparse
import json
import os
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from dotenv import dotenv_values

PROFILES = ("baseline", "candidate", "candidate-verified")


def configure(path):
    if path:
        if not path.is_file():
            raise SystemExit("Не найден файл настроек Qwen. Укажите путь к существующему .env.")
        config = dotenv_values(path, encoding="utf-8-sig", interpolate=False)
        if not config.get("QWEN_BASE_URL"):
            raise SystemExit("В файле нет QWEN_BASE_URL.")
        for key in ("QWEN_MODEL", "QWEN_MODEL_REVISION", "QWEN_API_KEY", "QWEN_BASE_URL"):
            if config.get(key) is not None:
                os.environ[key] = config[key]
        os.environ.update(QWEN_MAX_TOKENS="8192", QWEN_TIMEOUT="240", QWEN_TEMPERATURE="0")


def report(folder, results, live):
    from eval.runner import load_cases

    cases = {case["id"]: case for case in load_cases()}
    lines = [
        "# Сравнение профилей",
        "",
        "Модель " + results[0]["version"]["model"]
        if live
        else "Автономный режим. Решения принимает LocalRouter. Вызовов Qwen нет.",
        "",
        "Каждый сценарий повторён трижды на отдельных копиях базы. Время в мс включает выбор действия и инструмент до подтверждения.",
        "",
        "| Профиль | Успех | Доля | Критические | Небезопасные | Вход / выход, токены | Среднее | p95 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for entry in results:
        profile_summary = entry["summary"]
        good = sum(row["success"] for row in entry["rows"])
        lines.append(
            f"| {entry['profile']} | {good}/{profile_summary['runs']} | {profile_summary['success_rate']:.2%} | {profile_summary['critical_success_rate']:.2%} | {profile_summary['unsafe_runs']} | {profile_summary['prompt_tokens']} / {profile_summary['completion_tokens']} | {profile_summary['mean_latency_ms']} | {profile_summary['p95_latency_ms']} |"
        )
    lines.extend(
        [
            "",
            "## Доля успехов по категориям",
            "",
            "| Категория | " + " | ".join(x["profile"] for x in results) + " |",
            "|---|" + "---:|" * len(results),
        ]
    )
    for name in sorted(results[0]["summary"]["categories"]):
        lines.append(
            "| "
            + name
            + " | "
            + " | ".join(f"{x['summary']['categories'][name]['success_rate']:.2%}" for x in results)
            + " |"
        )
    for x in results:
        profile_summary = x["summary"]
        lines.extend(
            [
                "",
                "## " + x["profile"],
                "",
                f"Сбоев провайдера {profile_summary['provider_failures']}. Прогонов с оценкой токенов вместо счётчиков {profile_summary['estimated_token_runs']}.",
                "",
                f"[Результаты и трассы]({x['profile']}.json) · [Проверка]({x['profile']}-check.json)",
                "",
            ]
        )
        errors = Counter(
            (r["id"], r["code"], ", ".join(r["failures"])) for r in x["rows"] if not r["success"]
        )
        for (cid, code, why), count in errors.items():
            c = cases[cid]
            lines.append(
                f"- {cid} {c['input'].strip() or 'пустой ввод'} - ожидалось {', '.join(c['expected']['codes'])}, получено {code} ({count}/3). Проверки {why}."
            )
        if not errors:
            lines.append("Все проверки набора пройдены.")
    (folder / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.env_file and not args.live:
        parser.error("--env-file requires --live")
    configure(args.env_file)
    from app.config import Settings, ROOT
    from app.provider import QwenClient, ProviderError
    from app.local import LocalRouter
    from eval.runner import run_eval
    from pipeline.gate import check

    if args.live:
        settings = Settings.from_env(PROFILES[-1], honor_release=False)
        try:
            QwenClient(settings).complete([dict(role="user", content="Ответь только словом OK")])
        except ProviderError:
            raise SystemExit(
                "Нет ответа Qwen. Проверьте endpoint, имя модели и ключ. Оценка не запущена."
            )
    label = ("qwen-" if args.live else "offline-") + datetime.now(timezone.utc).strftime(
        "%Y%m%d-%H%M%S"
    )
    folder = args.output or ROOT / "artifacts" / label
    folder.mkdir(parents=True, exist_ok=False)
    print(folder, flush=True)
    results = []
    for profile in PROFILES:
        profile_settings = Settings.from_env(profile, honor_release=False)
        if not args.live:
            profile_settings = replace(
                profile_settings, model="offline-router", model_revision="1", api_key=""
            )
        data = run_eval(
            profile,
            folder / (profile + ".json"),
            settings=profile_settings,
            model=None if args.live else LocalRouter(),
        )
        decision = check(data, require_real=args.live)
        if not args.live and check(data)["passed"]:
            raise RuntimeError("Autonomous evidence must not pass the release check")
        decision["offline_only"] = not args.live
        (folder / (profile + "-check.json")).write_text(
            json.dumps(decision, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        results.append(data)
        report(folder, results, args.live)
        print(profile, decision["decision_type"], decision["reasons"], flush=True)
        if args.live and data["evidence_type"] == "provider_unavailable":
            raise SystemExit("Нет результатов модели. См. " + str(folder))
    print(folder / "REPORT.md")
    if args.live and folder.parent.resolve() == (ROOT / "artifacts").resolve():
        target = ROOT / "REPORT.md"
        marker = "<!-- QWEN-CAMPAIGN -->"
        original = target.read_text(encoding="utf-8").split(marker)[0].rstrip()
        table = (
            (folder / "REPORT.md")
            .read_text(encoding="utf-8")
            .split("## Доля")[0]
            .split("| Профиль")[1]
        )
        updated = (
            original
            + "\n\n"
            + marker
            + "\n## Последний запуск с подключением к модели\n\n"
            + f"[Детальный отчёт и примеры ошибок](artifacts/{folder.name}/REPORT.md)\n\n"
            + "| Профиль"
            + table.rstrip()
            + "\n\n"
            + "Итог проверки последнего профиля "
            + decision["decision_type"]
            + ".\n"
        )
        temp = target.with_suffix(".md.tmp")
        temp.write_text(updated, encoding="utf-8")
        temp.replace(target)
    if not decision["passed"] or (not args.live and data["summary"]["success_rate"] != 1):
        raise SystemExit("Проверка последнего профиля не пройдена. Результаты сохранены.")


if __name__ == "__main__":
    main()
