"""Choose a fresh DAG run directory or safely reuse evidence inside runtime/."""

from pathlib import Path
import hashlib


def resolve_run_directory(
    project_root: Path, dag_run_identifier: str, existing_run_directory: str | None
):
    project_root = project_root.resolve()
    runtime_root = (project_root / "runtime").resolve()
    if existing_run_directory is None:
        directory_identifier = hashlib.sha256(dag_run_identifier.encode()).hexdigest()[
            :20
        ]
        return runtime_root / "airflow-runs" / directory_identifier
    if not isinstance(existing_run_directory, str) or not existing_run_directory:
        raise ValueError("existing_run_directory must be a nonempty relative path")
    relative_path = Path(existing_run_directory)
    if relative_path.is_absolute():
        raise ValueError("Use a relative runtime/ path")
    run_directory = (project_root / relative_path).resolve()
    if not run_directory.is_relative_to(runtime_root) or run_directory == runtime_root:
        raise ValueError("Run directory must be inside runtime/")
    for filename in ("manifest.json", "evaluation.json", "mlflow_run.json"):
        if not (run_directory / filename).is_file():
            raise ValueError("Only an existing evaluated run can be reused")
    return run_directory
