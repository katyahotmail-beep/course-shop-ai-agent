FROM apache/airflow:2.10.5-python3.11
USER root
WORKDIR /work
COPY requirements*.txt Dockerfile ./
RUN python -m venv /opt/shop-python && /opt/shop-python/bin/python -m pip install --no-cache-dir -r requirements-ops.txt && /opt/shop-python/bin/python -m pip check
COPY app app
COPY eval eval
COPY profiles profiles
COPY prompts prompts
COPY shop shop
COPY tests tests
COPY document_search document_search
COPY dags dags
COPY pipeline pipeline
COPY ops ops
RUN mkdir -p /work/runtime && touch /work/runtime/.init && chown airflow:0 /work/runtime && ln -s /work/runtime/mlruns /work/mlruns
ENV SHOP_PROJECT_ROOT=/work SHOP_PIPELINE_PYTHON=/opt/shop-python/bin/python \
    AIRFLOW_HOME=/work/runtime/airflow AIRFLOW__CORE__DAGS_FOLDER=/work/dags \
    AIRFLOW__CORE__LOAD_EXAMPLES=False AIRFLOW__CORE__EXECUTOR=SequentialExecutor \
    AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=True AIRFLOW__CORE__UNIT_TEST_MODE=False \
    AIRFLOW__CORE__ENABLE_XCOM_PICKLING=False AIRFLOW__CORE__DAG_RUN_CONF_OVERRIDES_PARAMS=True \
    MLFLOW_TRACKING_URI=sqlite:////work/runtime/mlflow.db MLFLOW_REGISTRY_URI=sqlite:////work/runtime/mlflow.db \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER airflow
ENTRYPOINT ["/opt/shop-python/bin/python","-m","ops.orchestrate"]
CMD ["run"]
