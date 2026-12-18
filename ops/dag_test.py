"""Run by Airflow's Python, outside the MLflow virtual environment."""
import json
import sys
from pathlib import Path
import pendulum

sys.path.insert(0,'/work/dags')
from shop_agent_lifecycle import dag

name,number,output=sys.argv[1:]
run=dag.test(execution_date=pendulum.datetime(2025,2,1,tz="UTC").add(minutes=int(number)),
             run_conf={"profile":name,"existing_run_directory":"runtime/runs/"+name})
states={task.task_id:str(getattr(task.state,"value",task.state)) for task in run.get_task_instances()}
record=dict(dag_id=dag.dag_id,run_id=run.run_id,profile=name,
            state=getattr(run.state,"value",run.state),tasks=states,
            dependencies={t.task_id:sorted(t.downstream_task_ids) for t in dag.tasks})
Path(output).write_text(json.dumps(record,indent=2),encoding="utf-8")
