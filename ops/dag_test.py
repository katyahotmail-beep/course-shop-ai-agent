import json
import sys
from pathlib import Path
import pendulum

sys.path.insert(0, "/work/dags")
from shop_agent_lifecycle import dag

profile, output = sys.argv[1:]
run = dag.test(
    execution_date=pendulum.now("UTC"),
    run_conf={"profile": profile, "existing_run_directory": "runtime/runs/" + profile},
)
states = {
    task.task_id: str(getattr(task.state, "value", task.state)) for task in run.get_task_instances()
}
record = dict(
    dag_id=dag.dag_id,
    run_id=run.run_id,
    profile=profile,
    state=getattr(run.state, "value", run.state),
    tasks=states,
    dependencies={task.task_id: sorted(task.downstream_task_ids) for task in dag.tasks},
)
Path(output).write_text(json.dumps(record, indent=2), encoding="utf-8")
