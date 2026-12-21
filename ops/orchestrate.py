import os
from pathlib import Path
import shutil
import subprocess
import sys
import secrets
from pipeline import lifecycle
from ops.verify import load, decisions, PROFILES
from app.config import sha

ROOT = Path("/work/runtime")
EXPORT = ROOT / "export"
INPUT = Path("/measurements")


def run_dag(profile, label, passed):
    destination = EXPORT / (label + ".json")
    subprocess.run(["python", "ops/dag_test.py", profile, str(destination)], check=True)
    record = lifecycle.read(destination)
    expected = dict(
        prepare="success",
        evaluate="success",
        validate="success" if passed else "failed",
        publish="success" if passed else "upstream_failed",
    )
    if record["tasks"] != expected or record["state"] != ("success" if passed else "failed"):
        raise RuntimeError(f"Airflow {label}: {record}")
    return record


def execute():
    data = load(INPUT)
    gates = decisions(data)
    if gates["baseline"]["passed"]:
        raise RuntimeError("Baseline passed. A genuine blocked case is needed.")
    EXPORT.mkdir(parents=True, exist_ok=False)
    (ROOT / "mlruns").mkdir(exist_ok=True)
    subprocess.run(["airflow", "db", "migrate"], check=True)
    subprocess.run(["airflow", "dags", "reserialize"], check=True)
    runs = {}
    for profile in PROFILES:
        directory = ROOT / "runs" / profile
        lifecycle.prepare(directory, profile)
        shutil.copyfile(INPUT / (profile + ".json"), directory / "evaluation.json")
        runs[profile] = lifecycle.evaluate(directory)
        client = lifecycle.tracking()[1]
        client.set_tag(runs[profile], "measurement_time", data[profile]["created_at"])
        client.set_tag(runs[profile], "measurement_mode", "imported start.py live")
        client.set_tag(
            runs[profile], "manifest_scope", "integration container, provider URL unused"
        )
    records = []
    published = []
    for name in PROFILES:
        directory = ROOT / "runs" / name
        expected = lifecycle.release_gate(
            lifecycle.tracking()[1], data[name], data[name]["version"]
        )
        if expected["decision_type"] not in ("quality_block", "pass"):
            raise RuntimeError(expected["reasons"])
        passed = expected["passed"]
        old = (
            lifecycle.read(lifecycle.RELEASE / "active.json")
            if (lifecycle.RELEASE / "active.json").exists()
            else None
        )
        record = run_dag(name, name + "-dag", passed)
        records.append(record)
        validation = lifecycle.read(directory / "validation.json")
        if validation["passed"] != passed or validation["evaluation_sha256"] != sha(
            INPUT / (name + ".json")
        ):
            raise RuntimeError("Validation disagrees with source evidence")
        if passed:
            release = lifecycle.read(directory / "published.json")
            if release["run_id"] != runs[name] or release != lifecycle.read(
                lifecycle.RELEASE / "active.json"
            ):
                raise RuntimeError("Release mismatch")
            published.append(release)
        elif (directory / "published.json").exists() or old != (
            lifecycle.read(lifecycle.RELEASE / "active.json")
            if (lifecycle.RELEASE / "active.json").exists()
            else None
        ):
            raise RuntimeError("Blocked release changed active pointer")
        shutil.copytree(directory, EXPORT / name, ignore=shutil.ignore_patterns("model_bundle"))
    if not published:
        raise RuntimeError("No candidate passed. Check validation results.")
    active = published[-1]
    name = active["profile"]
    directory = ROOT / "runs" / name

    def snapshot():
        return {
            key: sha(directory / key)
            for key in (
                "evaluation.json",
                "published.json",
                "validation.json",
                "mlflow_run.json",
                "manifest.json",
            )
        }

    before = snapshot()
    records.append(run_dag(name, "repeat", True))
    if before != snapshot() or lifecycle.read(lifecycle.RELEASE / "active.json") != active:
        raise RuntimeError("Repeat changed evidence")
    lifecycle.write(
        EXPORT / "summary.json",
        dict(
            runs=runs,
            active=active,
            dag_runs=records,
            repeat_hashes=before,
            repeat_preserved=True,
            releases=published,
        ),
    )
    print("Airflow and MLflow verified", runs, active["release_id"])


def switch(release_id):
    rec = lifecycle.rollback(release_id)
    alias = lifecycle.tracking()[1].get_model_version_by_alias(lifecycle.REGISTRY, "champion")
    if alias.run_id != rec["run_id"] or lifecycle.read(lifecycle.RELEASE / "active.json") != rec:
        raise RuntimeError("Rollback failed")
    lifecycle.write(EXPORT / ("switch-" + release_id + ".json"), rec)


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "run":
        execute()
    elif command == "switch":
        switch(sys.argv[2])
    elif command == "ui":
        os.execv(
            "/opt/shop-python/bin/mlflow",
            [
                "mlflow",
                "ui",
                "--backend-store-uri",
                os.environ["MLFLOW_TRACKING_URI"],
                "--host",
                "0.0.0.0",
                "--port",
                "5000",
            ],
        )
    elif command == "airflow":
        token = secrets.token_urlsafe(16)
        result = subprocess.run(
            ["airflow", "users", "list", "-o", "json"], capture_output=True, check=True, text=True
        )
        if '"reviewer"' in result.stdout:
            args = ["reset-password", "-u", "reviewer", "-p", token]
        else:
            args = [
                "create",
                "-u",
                "reviewer",
                "-p",
                token,
                "-f",
                "Local",
                "-l",
                "Reviewer",
                "-r",
                "Admin",
                "-e",
                "reviewer@example.invalid",
            ]
        subprocess.run(["airflow", "users", *args], check=True)
        print("Local Airflow user reviewer, temporary password", token, flush=True)
        os.execvp("airflow", ["airflow", "webserver", "--workers", "1", "--port", "8080"])
    else:
        raise SystemExit("Unknown command")
