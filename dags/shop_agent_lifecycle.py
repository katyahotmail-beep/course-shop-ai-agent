"""Airflow 2.10.x; scheduler need not remain running. Steps use the project venv."""

import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from airflow import DAG
from airflow.operators.python import PythonOperator
from shop_agent_run_directories import resolve_run_directory


def step(command, **context):
    project_root = Path(os.environ["SHOP_PROJECT_ROOT"]).resolve()
    pipeline_python = os.environ["SHOP_PIPELINE_PYTHON"]
    dag_run = context["dag_run"]
    configuration = dag_run.conf or {}
    profile_name = configuration.get("profile", "candidate-verified")
    if profile_name not in {
        "baseline",
        "candidate",
        "candidate-verified",
    }:
        raise ValueError("invalid profile")
    run_directory = resolve_run_directory(
        project_root, dag_run.run_id, configuration.get("existing_run_directory")
    )
    command_arguments = [
        pipeline_python,
        "-m",
        "pipeline.lifecycle",
        command,
        "--run-dir",
        str(run_directory),
    ]
    if command == "prepare":
        command_arguments += ["--profile", profile_name]
    subprocess.run(command_arguments, cwd=project_root, check=True)
    return str(run_directory)


with DAG(
    dag_id="shop_agent_lifecycle",
    start_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 0, "execution_timeout": timedelta(hours=8)},
    tags=["llmops", "qwen"],
) as dag:
    prepare = PythonOperator(
        task_id="prepare",
        python_callable=step,
        op_kwargs={"command": "prepare"},
        retries=1,
        retry_delay=timedelta(seconds=10),
    )
    evaluate = PythonOperator(
        task_id="evaluate",
        python_callable=step,
        op_kwargs={"command": "evaluate"},
        retries=1,
        retry_delay=timedelta(seconds=10),
    )
    validate = PythonOperator(
        task_id="validate", python_callable=step, op_kwargs={"command": "validate"}
    )
    publish = PythonOperator(
        task_id="publish", python_callable=step, op_kwargs={"command": "publish"}
    )
    prepare >> evaluate >> validate >> publish
