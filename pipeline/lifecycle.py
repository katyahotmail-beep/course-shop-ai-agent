from __future__ import annotations
import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from app.config import ROOT, Settings, sha, fingerprint
from eval.runner import run_eval, dataset_hash, dataset_versions
from eval.diagnose import catalogue
from .gate import check, MAX_CORE_LOSS

EXPERIMENT = "shop-agent-lifecycle"
REGISTRY = "shop-agent"
RELEASE = ROOT / "runtime" / "release"


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary_path.replace(path)


def git(command, fallback):
    try:
        return subprocess.check_output(
            ["git", *command], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return fallback


def lineage(profile):
    settings = Settings.from_env(profile, honor_release=False)
    # Never persist credentials, URL query, or raw hostname (endpoint may be private).
    endpoint = urlsplit(settings.base_url)
    dependency_versions = {}
    for name in ("fastapi", "httpx", "uvicorn", "pydantic", "python-dotenv", "mlflow"):
        try:
            dependency_versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            dependency_versions[name] = "not installed"
    return {
        "schema_version": 5,
        "gate_policy": {
            "absolute_core_rate": 0.85,
            "max_core_loss": MAX_CORE_LOSS,
            "max_regressed_core_pairs": MAX_CORE_LOSS,
        },
        "profile": profile,
        "version": settings.version(),
        "git_commit": os.environ.get("BUILD_COMMIT")
        or git(["rev-parse", "HEAD"], "unavailable"),
        "git_tag": git(["describe", "--tags", "--exact-match"], "untagged"),
        "git_dirty": bool(git(["status", "--porcelain"], "")),
        "python": platform.python_version(),
        "packages": dependency_versions,
        "eval_sha256": dataset_hash(),
        "eval_files": dataset_versions(),
        "data_sha256": {
            artifact_entry: sha(ROOT / "shop" / artifact_entry)
            for artifact_entry in ("shop.sql", "rules.md", "courses.md", "policy.json")
        },
        "provider": {
            "type": "local_qwen_openai_compatible",
            "scheme": endpoint.scheme,
            "port": endpoint.port,
            "path": endpoint.path,
            "model_id": settings.model,
            "model_revision": settings.model_revision,
            "weights_version_note": "QWEN_MODEL_REVISION is operator-declared; record exact provider digest when available",
        },
        "command": f"python -m pipeline.lifecycle run --profile {profile} --run-dir <run-dir>",
        "seed": "not supplied by compatible API; temperature fixed, nondeterminism possible",
        "repeats": 3,
    }


def same_inputs(previous_inputs, current_inputs):
    # Dirty status is useful lineage context but can change because transient,
    # untracked outputs appear (e.g. a run folder); compare actual content hashes
    # and Git commit instead. The original status remains in the manifest.
    return {k: v for k, v in previous_inputs.items() if k != "git_dirty"} == {
        k: v for k, v in current_inputs.items() if k != "git_dirty"
    }


def prepare(run_dir: Path, profile: str):
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "manifest.json"
    manifest_inputs = lineage(profile)
    if path.exists():
        if not same_inputs(read(path)["inputs"], manifest_inputs):
            raise RuntimeError(
                "Existing run has different inputs; choose new run directory"
            )
        return read(path)
    result = {"created_at": now(), "inputs": manifest_inputs}
    write(path, result)
    return result


def verify_inputs(run_dir):
    manifest_inputs = read(run_dir / "manifest.json")["inputs"]
    if not same_inputs(manifest_inputs, lineage(manifest_inputs["profile"])):
        raise RuntimeError("Inputs changed since prepare; new run required")
    return manifest_inputs


def tracking():
    import mlflow
    from mlflow.tracking import MlflowClient

    tracking_uri = os.environ.get(
        "MLFLOW_TRACKING_URI", f"sqlite:///{ROOT/'runtime'/'mlflow.db'}"
    )
    (ROOT / "runtime").mkdir(exist_ok=True)
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_registry_uri(os.environ.get("MLFLOW_REGISTRY_URI", tracking_uri))
    experiment = mlflow.set_experiment(EXPERIMENT)
    return mlflow, MlflowClient(), experiment


def evaluate(run_dir):
    manifest_inputs = verify_inputs(run_dir)
    evidence = run_dir / "evaluation.json"
    if not evidence.exists():
        run_eval(manifest_inputs["profile"], evidence, 3)
    data = read(evidence)
    if (
        data["version"] != manifest_inputs["version"]
        or data["eval_sha256"] != manifest_inputs["eval_sha256"]
        or data.get("eval_files") != manifest_inputs["eval_files"]
    ):
        raise RuntimeError("Evaluation mismatch")
    mlflow, client, experiment = tracking()
    tracking_run_file = run_dir / "mlflow_run.json"
    if tracking_run_file.exists():
        tracking_run_id = read(tracking_run_file)["run_id"]
        existing = client.get_run(tracking_run_id)
        if existing.data.tags.get("source_hash") not in (
            None,
            manifest_inputs["version"]["source_hash"],
        ):
            raise RuntimeError("Run lineage mismatch")
        if existing.info.status == "FINISHED" and existing.data.tags.get(
            "evidence_sha256"
        ) == sha(evidence):
            return tracking_run_id
    else:
        tracking_run = client.create_run(
            experiment.experiment_id,
            tags={
                "mlflow.runName": manifest_inputs["profile"] + "-" + run_dir.name,
                "source_hash": manifest_inputs["version"]["source_hash"],
            },
        )
        tracking_run_id = tracking_run.info.run_id
        write(
            tracking_run_file,
            {
                "run_id": tracking_run_id,
                "experiment_id": experiment.experiment_id,
                "experiment": EXPERIMENT,
            },
        )
    with mlflow.start_run(run_id=tracking_run_id):
        mlflow.log_params(
            {
                "profile": manifest_inputs["profile"],
                "model": manifest_inputs["version"]["model"],
                "model_revision": manifest_inputs["version"]["model_revision"],
                "retriever": manifest_inputs["version"]["retriever"],
                "python": manifest_inputs["python"],
                "repeats": 3,
                **manifest_inputs["version"]["generation"],
                "prompt_sha256": manifest_inputs["version"]["prompt_sha256"],
            }
        )
        mlflow.set_tags(
            {
                "git_commit": manifest_inputs["git_commit"],
                "eval_sha256": manifest_inputs["eval_sha256"],
                "source_hash": manifest_inputs["version"]["source_hash"],
                "evidence_sha256": sha(evidence),
                "evidence_type": data["evidence_type"],
                "version_fingerprint": fingerprint(manifest_inputs["version"]),
            }
        )
        metrics = {
            k: v for k, v in data["summary"].items() if isinstance(v, (int, float))
        }
        for group in ("categories", "suites"):
            for name, values in data["summary"][group].items():
                metrics[f"{group}.{name}.success_rate"] = values["success_rate"]
        mlflow.log_metrics(metrics)
        mlflow.log_artifact(str(run_dir / "manifest.json"))
        mlflow.log_artifact(str(evidence))
        diagnosis = run_dir / "error_catalogue.json"
        write(diagnosis, catalogue(data))
        mlflow.log_artifact(str(diagnosis))
        if data["rows"]:
            mlflow.log_dict(data["rows"][0], "trace_example.json")
        mlflow.log_artifact(
            str(
                ROOT
                / "prompts"
                / (
                    read(ROOT / "profiles" / f"{manifest_inputs['profile']}.json")[
                        "prompt"
                    ]
                )
            ),
            artifact_path="prompt",
        )
    return tracking_run_id


def champion_context(client):
    """The local pointer and Registry alias must agree; load immutable eval by run ID."""
    from mlflow.exceptions import MlflowException

    path = RELEASE / "active.json"
    reference = None
    try:
        # get_model_version_by_alias reports INVALID_PARAMETER_VALUE even
        # for a missing model in MLflow 2.22; inspect registered-model aliases
        # instead of interpreting every alias error as "first release".
        try:
            model = client.get_registered_model(REGISTRY)
        except MlflowException as exc:
            if exc.error_code != "RESOURCE_DOES_NOT_EXIST":
                raise
            model = None
        alias = (
            client.get_model_version_by_alias(REGISTRY, "champion")
            if model and "champion" in model.aliases
            else None
        )
        if not path.exists() and alias is None:
            if any((RELEASE / "history").glob("*.json")):
                raise ValueError("Release history exists but champion is missing")
            return False, None, None, None
        if not path.exists() or alias is None:
            raise ValueError("Registry alias and active pointer must both exist")
        release_record = read(path)
        reference = {
            k: release_record[k]
            for k in (
                "release_id",
                "run_id",
                "registry_version",
                "evaluation_sha256",
                "eval_sha256",
                "version_fingerprint",
            )
        }
        if (
            str(alias.version) != release_record["registry_version"]
            or alias.run_id != release_record["run_id"]
        ):
            raise ValueError("Registry alias and active pointer disagree")
        run = client.get_run(release_record["run_id"])
        if (
            run.data.tags.get("quality_gate") != "passed"
            or run.data.tags.get("evidence_sha256")
            != release_record["evaluation_sha256"]
        ):
            raise ValueError("Champion tracking tags mismatch")
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            artifact = Path(
                client.download_artifacts(
                    release_record["run_id"], "evaluation.json", td
                )
            )
            if sha(artifact) != release_record["evaluation_sha256"]:
                raise ValueError("Champion evidence hash mismatch")
            data = read(artifact)
        if (
            data["eval_sha256"] != release_record["eval_sha256"]
            or fingerprint(data["version"]) != release_record["version_fingerprint"]
        ):
            raise ValueError("Champion lineage mismatch")
        return True, data, reference, None
    except Exception as exc:
        # Missing/inaccessible/corrupt evidence must never mean "first release".
        return True, None, reference, type(exc).__name__


def release_gate(client, data, version):
    required, champion, reference, error = champion_context(client)
    result = check(
        data,
        expected_version=version,
        champion_evidence=champion,
        champion_required=required,
    )
    result.update(champion_reference=reference, champion_error=error)
    return result


def validate(run_dir):
    manifest_inputs = verify_inputs(run_dir)
    data = read(run_dir / "evaluation.json")
    mlflow, client, _ = tracking()
    tracking_run_id = read(run_dir / "mlflow_run.json")["run_id"]
    # Re-validating an already published run cannot redefine its immutable evidence.
    if (run_dir / "published.json").exists():
        return read(run_dir / "validation.json")
    result = release_gate(client, data, manifest_inputs["version"])
    result.update(
        {
            "evaluation_sha256": sha(run_dir / "evaluation.json"),
            "profile": manifest_inputs["profile"],
        }
    )
    write(run_dir / "validation.json", result)
    client.log_artifact(tracking_run_id, str(run_dir / "validation.json"))
    client.set_tag(
        tracking_run_id, "quality_gate", "passed" if result["passed"] else "blocked"
    )
    client.set_tag(tracking_run_id, "gate_decision", result["decision_type"])
    client.set_tag(
        tracking_run_id,
        "comparison_champion",
        (result["champion_reference"] or {}).get("release_id", "none"),
    )
    client.set_tag(
        tracking_run_id, "validation_sha256", sha(run_dir / "validation.json")
    )
    return result


def update_pointer(release_record):
    """Atomic local release pointer; prior release history is retained."""
    RELEASE.mkdir(parents=True, exist_ok=True)
    history = RELEASE / "history" / f"{release_record['release_id']}.json"
    if history.exists() and read(history) != release_record:
        raise RuntimeError("Release ID conflict")
    if not history.exists():
        write(history, release_record)
    active = RELEASE / "active.json"
    if active.exists():
        previous = read(active)
        if previous["release_id"] == release_record["release_id"]:
            return
        write(RELEASE / "previous.json", previous)
    write(active, release_record)


def publish(run_dir):
    manifest_inputs = verify_inputs(run_dir)
    evidence = read(run_dir / "evaluation.json")
    validation = read(run_dir / "validation.json")
    # Recompute, compare hash and rule; never trust only a stale validation marker.
    gate = check(evidence, expected_version=manifest_inputs["version"])
    if (
        not validation["passed"]
        or not gate["passed"]
        or validation["evaluation_sha256"] != sha(run_dir / "evaluation.json")
    ):
        raise RuntimeError("Publish blocked by quality gate")
    published = run_dir / "published.json"
    if published.exists():
        return read(published)
    mlflow, client, _ = tracking()
    tracking_run_id = read(run_dir / "mlflow_run.json")["run_id"]
    gate = release_gate(client, evidence, manifest_inputs["version"])
    if (
        not gate["passed"]
        or gate["champion_reference"] != validation.get("champion_reference")
        or gate["relative_gate"] != validation.get("relative_gate")
    ):
        raise RuntimeError(
            "Current champion comparison changed or failed; revalidate before publish"
        )
    run = client.get_run(tracking_run_id)
    if (
        run.data.tags.get("validation_sha256") != sha(run_dir / "validation.json")
        or run.data.tags.get("evidence_sha256") != sha(run_dir / "evaluation.json")
        or run.data.tags.get("quality_gate") != "passed"
    ):
        raise RuntimeError("MLflow evidence does not match successful validation")
    # Record a usable pyfunc wrapper with the actual prompts, profile and fixture data version.
    import mlflow.pyfunc
    from .registry_model import AgentReleaseModel

    bundle = run_dir / "model_bundle"
    if not bundle.exists():
        for folder in ("profiles", "prompts", "shop"):
            shutil.copytree(ROOT / folder, bundle / folder, dirs_exist_ok=True)
        write(bundle / "manifest.json", manifest_inputs)
    existing = [
        v
        for v in client.search_model_versions(f"name = '{REGISTRY}'")
        if v.run_id == tracking_run_id
    ]
    if existing:
        model_version = existing[0]
    else:
        # A retry may encounter an already logged wrapper; check artifacts first.
        if not any(
            artifact_entry.path == "agent"
            for artifact_entry in client.list_artifacts(tracking_run_id)
        ):
            with mlflow.start_run(run_id=tracking_run_id):
                mlflow.pyfunc.log_model(
                    artifact_path="agent",
                    python_model=AgentReleaseModel(),
                    artifacts={"bundle": str(bundle)},
                    code_paths=[str(ROOT / "app"), str(ROOT / "pipeline")],
                    pip_requirements=[
                        line
                        for line in (ROOT / "requirements.txt").read_text().splitlines()
                        if line
                    ]
                    + ["mlflow==2.22.0", "sqlalchemy==2.0.41"],
                    signature=mlflow.models.ModelSignature(
                        inputs=mlflow.types.Schema(
                            [mlflow.types.ColSpec("string", "text")]
                        ),
                        outputs=mlflow.types.Schema(
                            [
                                mlflow.types.ColSpec("string", "code"),
                                mlflow.types.ColSpec("string", "answer"),
                                mlflow.types.ColSpec("string", "version"),
                            ]
                        ),
                    ),
                )
        model_version = mlflow.register_model(
            f"runs:/{tracking_run_id}/agent", REGISTRY
        )
    release_record = {
        "release_id": f"{REGISTRY}-v{model_version.version}",
        "registry_name": REGISTRY,
        "registry_version": str(model_version.version),
        "run_id": tracking_run_id,
        "profile": manifest_inputs["profile"],
        "model": manifest_inputs["version"]["model"],
        "model_revision": manifest_inputs["version"]["model_revision"],
        "generation": manifest_inputs["version"]["generation"],
        "limits": manifest_inputs["version"]["limits"],
        "version_fingerprint": fingerprint(manifest_inputs["version"]),
        "data_sha256": manifest_inputs["data_sha256"],
        "eval_files": manifest_inputs["eval_files"],
        "source_hash": manifest_inputs["version"]["source_hash"],
        "git_commit": manifest_inputs["git_commit"],
        "eval_sha256": manifest_inputs["eval_sha256"],
        "evaluation_sha256": sha(run_dir / "evaluation.json"),
        "champion_reference": validation.get("champion_reference"),
        "relative_gate": validation["relative_gate"],
    }
    client.set_registered_model_alias(REGISTRY, "champion", str(model_version.version))
    update_pointer(release_record)
    write(published, release_record)
    return release_record


def rollback(release_id):
    path = RELEASE / "history" / f"{release_id}.json"
    if (
        not path.exists()
        or not release_id.startswith(REGISTRY + "-v")
        or not release_id.removeprefix(REGISTRY + "-v").isdigit()
    ):
        raise RuntimeError("Choose an existing qualified release ID")
    release_record = read(path)
    manifest_inputs = lineage(release_record["profile"])
    if (
        manifest_inputs["version"]["source_hash"] != release_record["source_hash"]
        or manifest_inputs["version"]["model"] != release_record["model"]
        or manifest_inputs["version"]["generation"] != release_record["generation"]
        or manifest_inputs["version"]["model_revision"]
        != release_record.get("model_revision", "unspecified")
        or fingerprint(manifest_inputs["version"])
        != release_record.get("version_fingerprint")
    ):
        raise RuntimeError(
            "Check out matching Git commit and restore configuration before rollback"
        )
    _, client, _ = tracking()
    model_version = client.get_model_version(
        REGISTRY, release_record["registry_version"]
    )
    if model_version.run_id != release_record["run_id"]:
        raise RuntimeError("Registry lineage mismatch")
    client.set_registered_model_alias(
        REGISTRY, "champion", release_record["registry_version"]
    )
    update_pointer(release_record)
    return release_record


def main():
    parser = argparse.ArgumentParser()
    command_parsers = parser.add_subparsers(dest="command", required=True)
    for command in ("prepare", "evaluate", "validate", "publish", "run"):
        command_parser = command_parsers.add_parser(command)
        command_parser.add_argument("--run-dir", type=Path, required=True)
        if command in ("prepare", "run"):
            command_parser.add_argument(
                "--profile",
                required=True,
                choices=[
                    "baseline",
                    "candidate",
                    "candidate-verified",
                ],
            )
    rollback_parser = command_parsers.add_parser("rollback")
    rollback_parser.add_argument("--release-id", required=True)
    a = parser.parse_args()
    try:
        if a.command == "rollback":
            print(json.dumps(rollback(a.release_id), indent=2))
            return 0
        selected_run_directory = a.run_dir.resolve()
        if a.command == "prepare":
            print(json.dumps(prepare(selected_run_directory, a.profile), indent=2))
        elif a.command == "evaluate":
            print("MLflow run:", evaluate(selected_run_directory))
        elif a.command == "validate":
            gate_result = validate(selected_run_directory)
            print(json.dumps(gate_result, indent=2))
            return 0 if gate_result["passed"] else 2
        elif a.command == "publish":
            print(json.dumps(publish(selected_run_directory), indent=2))
        elif a.command == "run":
            prepare(selected_run_directory, a.profile)
            print("MLflow run:", evaluate(selected_run_directory))
            gate_result = validate(selected_run_directory)
            if not gate_result["passed"]:
                print("BLOCKED:", gate_result["reasons"], file=sys.stderr)
                return 2
            print(json.dumps(publish(selected_run_directory), indent=2))
        return 0
    except (RuntimeError, OSError, KeyError, ValueError) as exc:
        print("Pipeline failed:", str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
