"""Проверка измерений и выпуск агента в Docker Desktop."""

import argparse
import io
import tarfile
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import uuid
from urllib.parse import urlsplit
import httpx
from app.config import ROOT
from app.monitor import read_jsonl, report
from eval.campaign import configure, report as campaign_report
from ops.verify import PROFILES, load, decisions, key
from pipeline.lifecycle import read, write
from pipeline.release_evidence import collect

os.chdir(ROOT)
STATE = ROOT / "runtime/dual-last.json"


def command(*arguments, capture=False, **process_options):
    process = subprocess.run(
        list(map(str, arguments)),
        check=True,
        stdout=subprocess.PIPE if capture else None,
        **process_options,
    )
    return process.stdout.decode("utf-8").strip() if capture else None


def docker(*arguments, **process_options):
    return command("docker", *arguments, **process_options)


def find_input(path):
    if path:
        return path.resolve()
    options = sorted((ROOT / "artifacts").glob("qwen-*"))
    if not options:
        raise SystemExit(
            "Нет сохранённого Qwen. Запустите python dual.py live или укажите --from-dir."
        )
    return options[-1]


def configure_connection(path):
    path = path or (ROOT / ".env")
    if path.is_file():
        configure(path)
    else:
        raise SystemExit("Укажите --env-file с местом хранения настроек Qwen.")
    address = os.environ["QWEN_BASE_URL"]
    url = urlsplit(address)
    if not url.hostname or url.username or url.password or url.query or url.fragment:
        raise SystemExit("Используйте обычный адрес API без токена и параметров в URL.")
    if url.hostname in ("127.0.0.1", "localhost", "::1"):
        os.environ["QWEN_BASE_URL"] = url._replace(
            netloc="host.docker.internal" + (":" + str(url.port) if url.port else "")
        ).geturl()
    return path


def environment_flags(names):
    return [flag for name in names if name in os.environ for flag in ("-e", name)]


def launch(state, action, *extra):
    options = ["--rm", "--mount", "type=volume,source=" + state["volume"] + ",target=/work/runtime"]
    if action in ("ui", "airflow"):
        options += ["-p", "127.0.0.1:" + ("5051:5000" if action == "ui" else "8085:8080")]
    else:
        options += ["--network", "none"]
    if action == "run":
        options += [
            "--mount",
            f"type=bind,source={ROOT / state['input']},target=/measurements,readonly",
        ]
    options += environment_flags(
        ["QWEN_MODEL", "QWEN_MODEL_REVISION", "QWEN_MAX_TOKENS", "QWEN_TEMPERATURE", "QWEN_TIMEOUT"]
    )
    docker("run", *options, "-e", "BUILD_COMMIT=" + state["commit"], state["ops"], action, *extra)


def export(state, folder):
    temporary_container = docker(
        "create",
        "--mount",
        "type=volume,source=" + state["volume"] + ",target=/work/runtime",
        state["ops"],
        "run",
        capture=True,
    )
    try:
        folder.mkdir(exist_ok=True, parents=True)
        docker("cp", temporary_container + ":/work/runtime/export/.", folder)
    finally:
        docker("rm", temporary_container)


def smoke(state, folder, release, label):
    destination = folder / "deployment" / label
    destination.mkdir(parents=True, exist_ok=False)
    pointer = destination / "active.json"
    write(pointer, release)
    name = "shop-verify-" + uuid.uuid4().hex[:12]
    arguments = [
        "--name",
        name,
        "-p",
        "127.0.0.1::8080",
        "-e",
        "USE_PUBLISHED_RELEASE=1",
        "--mount",
        f"type=bind,source={pointer},target=/app/runtime/release/active.json,readonly",
    ]
    arguments += environment_flags(
        [
            "QWEN_MODEL",
            "QWEN_MODEL_REVISION",
            "QWEN_MAX_TOKENS",
            "QWEN_TIMEOUT",
            "QWEN_TEMPERATURE",
            "QWEN_BASE_URL",
            "QWEN_API_KEY",
        ]
    )
    container_identifier = docker("run", "-d", *arguments, state["api"], capture=True)
    try:
        url = (
            "http://"
            + docker("port", container_identifier, "8080/tcp", capture=True).splitlines()[0]
        )
        for _ in range(60):
            try:
                if httpx.get(url + "/health", timeout=2, trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("API not ready")
        result = collect(state["api"], name, pointer, url)
        write(destination / "smoke.json", result)
        docker(
            "cp",
            container_identifier + ":/app/runtime/requests.jsonl",
            destination / "requests.jsonl",
        )
        write(destination / "monitor.json", report(read_jsonl(destination / "requests.jsonl")))
    finally:
        docker("rm", "-f", container_identifier)


def describe(folder, summary, state):
    active = summary["active"]
    lines = [
        "# Результаты проверки и отката выпуска",
        "",
        "Коммит интеграции `" + state["commit"] + "`. Образ API `" + state["api"] + "`.",
        "",
        "Реестр shop-agent, эксперимент shop-agent-lifecycle. Активная версия "
        + active["release_id"]
        + ", профиль "
        + active["profile"]
        + ", MLflow run `"
        + active["run_id"]
        + "`.",
        "",
        "SHA-256 исходных файлов агента `" + active["source_hash"] + "`.",
        "",
        "[Сравнение и ошибки](measurements/REPORT.md) · [Запуски и зависимости DAG](summary.json)",
        "",
        "| Профиль | Run ID | Успех | Решение |",
        "|---|---|---:|---|",
    ]
    for name in PROFILES:
        validation = read(folder / name / "validation.json")
        lines.append(
            f"| [{name}]({name}/manifest.json) | {summary['runs'][name]} | {validation['summary']['success_rate']:.2%} | [{validation['decision_type']}]({name}/validation.json) |"
        )
    lines += ["", "## Airflow", ""]
    for execution in summary["dag_runs"]:
        lines.append(
            f"- {execution['profile']} {execution['run_id']} → {execution['state']} ({execution['tasks']['validate']}, {execution['tasks']['publish']})"
        )
    lines += [
        "",
        "Контрольные суммы результатов сохранились при повторе.",
        "",
        "## Проверки сервиса",
        "",
    ]
    for result in sorted((folder / "deployment").glob("*/monitor.json")):
        label = result.parent.name
        lines.append(
            f"- {label} · [Ответы](deployment/{label}/smoke.json) · [Мониторинг](deployment/{label}/monitor.json)"
        )
    if len(summary["releases"]) < 2:
        lines.append("Для проверки отката нужна вторая допущенная версия. Откат не выполнялся.")
    (folder / "RESULTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def deploy(state):
    folder = ROOT / state["output"]
    summary = read(folder / "summary.json")
    active = summary["active"]
    stamp = uuid.uuid4().hex[:6]
    launch(state, "switch", active["release_id"])
    smoke(state, folder, active, stamp + "-1-active")
    if len(summary["releases"]) >= 2:
        previous = summary["releases"][-2]
        try:
            launch(state, "switch", previous["release_id"])
            smoke(state, folder, previous, stamp + "-2-rollback")
        finally:
            launch(state, "switch", active["release_id"])
        smoke(state, folder, active, stamp + "-3-restored")
    export(state, folder)
    describe(folder, summary, state)
    print("Готово", folder / "RESULTS.md")


def build_images(state, builder):
    context = subprocess.check_output(["git", "archive", "--format=tar", "HEAD"])
    build = ["build"]
    api_dockerfile = "Dockerfile"
    if builder:
        build = ["buildx", "build", "--builder", builder, "--platform", "linux/amd64", "--load"]
        api_dockerfile = "Dockerfile.bookworm"
        # Временный файл сборки не меняет исходный Dockerfile в составе образа.
        buffer = io.BytesIO(context)
        with tarfile.open(fileobj=buffer, mode="a") as archive:
            original = subprocess.check_output(["git", "show", "HEAD:Dockerfile"])
            first_line, separator, instructions = original.partition(b"\n")
            if first_line != b"FROM python:3.11-slim":
                raise ValueError("Проверьте базовый образ в Dockerfile")
            content = b"FROM python:3.11-slim-bookworm" + separator + instructions
            entry = tarfile.TarInfo(api_dockerfile)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
        context = buffer.getvalue()

    for component, filename in [("ops", "ops/Dockerfile"), ("api", api_dockerfile)]:
        options = ["--pull", "--no-cache"] if builder and component == "ops" else []
        docker(
            *build,
            *options,
            "--build-arg",
            "BUILD_COMMIT=" + state["commit"],
            "-f",
            filename,
            "-t",
            state[component],
            "-",
            input=context,
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["live", "import", "deploy", "ui", "airflow", "check"])
    parser.add_argument("--from-dir", type=Path)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--bookworm-builder", help="Имя сборщика Buildx для сборки API на Bookworm")
    arguments = parser.parse_args()
    if arguments.mode in ("ui", "airflow"):
        return launch(read(STATE), arguments.mode)
    if arguments.mode == "check":
        return command(sys.executable, "-m", "unittest", "ops.test_dual", "-v")
    if arguments.mode == "live":
        environment_file = arguments.env_file or (ROOT / ".env")
        command(sys.executable, "start.py", "live", "--env-file", environment_file)
    configure_connection(arguments.env_file)
    if arguments.mode == "deploy":
        return deploy(read(STATE))
    folder = find_input(arguments.from_dir)
    data = load(folder)
    gates = decisions(data)
    for name, validation in gates.items():
        print(name, validation["decision_type"], validation["reasons"])
    if gates["baseline"]["passed"] or not any(gates[n]["passed"] for n in PROFILES[1:]):
        raise SystemExit(
            "Для демонстрации нужны блокировка baseline и допущенный кандидат. См. отчёт Qwen."
        )
    commit = command("git", "rev-parse", "HEAD", capture=True)
    command(
        "git",
        "diff",
        "--quiet",
        "HEAD",
        "--",
        "app",
        "shop",
        "prompts",
        "profiles",
        "pipeline",
        "dags",
        "eval",
        "tests",
        "ops",
        "dual.py",
        "Dockerfile",
        "requirements.txt",
        "requirements-ops.txt",
    )
    docker("version", "--format", "{{.Server.Version}}")
    integration_identifier = key(folder) + "-" + uuid.uuid4().hex[:6]
    target = ROOT / "artifacts" / ("dual-" + integration_identifier)
    destination = target / "measurements"
    destination.mkdir(parents=True)
    for name in PROFILES:
        shutil.copyfile(folder / (name + ".json"), destination / (name + ".json"))
        write(destination / (name + "-check.json"), dict(gates[name], offline_only=False))
    campaign_report(destination, list(data.values()), True)
    write(
        target / "import.json",
        dict(
            measured_at={
                profile: measurement["created_at"] for profile, measurement in data.items()
            },
            import_python=platform.python_version(),
            integration_commit=commit,
            measurement_command="python start.py live",
            source_hash=data["baseline"]["version"]["source_hash"],
            note="Imported by exact source and dataset hashes. No inference in Airflow. Import environment may differ from measurement host.",
        ),
    )
    state = dict(
        volume="course-dual-" + integration_identifier,
        api="course-dual-api:" + commit[:12],
        ops="course-dual-ops:" + commit[:12],
        input=destination.relative_to(ROOT).as_posix(),
        output=target.relative_to(ROOT).as_posix(),
        commit=commit,
    )
    build_images(state, arguments.bookworm_builder)
    docker("volume", "create", state["volume"])
    write(STATE, state)
    try:
        launch(state, "run")
    finally:
        export(state, target)
    deploy(state)


if __name__ == "__main__":
    main()
