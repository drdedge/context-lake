"""The agents as an Airflow DAG: one task for each job, so that one failing does not hold up the others.

Needs ``pip install ./agents`` on the workers, and ECL_URL, ECL_AGENT_KEYS and ECL_AGENT_MODEL in their environment.
A task fails when a run could not be finished (exit code 1) or the settings are wrong (2). Trying again is safe.
"""

from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

with DAG(
    dag_id="ecl_agents", schedule="0 6 * * 1-5", start_date=datetime(2027, 1, 1), catchup=False, max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=10)},
):
    for job in ("pages", "consistency", "gaps", "proposals"):
        BashOperator(task_id=job, bash_command=f"python -m ecl_agents run {job}", append_env=True)
