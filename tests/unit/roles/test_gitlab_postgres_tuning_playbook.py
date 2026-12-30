"""PostgreSQL tuning and migration readiness through the real GitLab playbook."""

import copy
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("execution", Path(__file__).with_name("test_gitlab_operator_playbook.py"))
ex = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ex)
cluster, run, pytestmark = ex.cluster, ex.run, ex.pytestmark
FULL = {**ex.APP, **ex.S3}
KEPT = [("PersistentVolumeClaim", "gitlab-postgresql"), ("Secret", "gitlab-db-secret")]
JOB = "gitlab-migrations-abc1234"
LOG = ('psql:/srv/gitlab/db/structure.sql:59105: ERROR:  out of shared memory\n'
       'HINT:  You might need to increase "max_locks_per_transaction".\nrake aborted!\nfailed to execute:\n')


def database(cluster):
    return cluster.get("Deployment", "gitlab-postgresql")


def container(cluster):
    return database(cluster)["spec"]["template"]["spec"]["containers"][0]


def untune(cluster):
    """Turn the Deployment into one created before ADO tuned PostgreSQL."""
    db = container(cluster)
    del db["args"], db["resources"]
    db["command"][2] = db["command"][2].replace(' "$@"', "")
    database(cluster)["spec"]["strategy"] = {"type": "RollingUpdate"}
    cluster.writes.clear()


def migrating(cluster, restarts=0, **status):
    """Make the operator report an unfinished migration."""
    def apply(cr):
        cr["status"] = {"phase": "Preparing"}
        for kind, name, _ in ex.WORKLOADS[:2]:
            cluster.objects.pop((kind, name), None)
        cluster.put(ex.workload("Job", JOB, "migrations", **(status or {"active": 1})))
        entry = {"name": "migrations", "restartCount": restarts, "state": {"running": {}}}
        if restarts:
            entry["lastState"] = {"terminated": {"exitCode": 1, "reason": "Error"}}
        pod = cluster.put(ex.obj("Pod", JOB + "-x", status={"phase": "Running", "containerStatuses": [entry]}))
        pod["metadata"]["labels"] = {"app": "migrations", "job-name": JOB}
        cluster.logs[(JOB + "-x", True)] = LOG
    return apply


@pytest.mark.parametrize("ansible", ex.VERSIONS)
def test_tuning_is_applied_reconciled_and_idempotent(run, cluster, ansible):
    code, out = run(FULL, ansible)
    assert code == 0, out
    tuned = copy.deepcopy(container(cluster))
    assert "max_locks_per_transaction=256" in tuned["args"] and "max_connections=400" in tuned["args"]
    assert tuned["resources"] == {"requests": {"memory": "4Gi"}}
    assert database(cluster)["spec"]["strategy"] == {"type": "Recreate"}
    assert "Verified PostgreSQL settings: max_connections=400" in out
    assert not cluster.list("Pod")

    code, out = run(ex.APP, ansible)
    assert code == 0 and cluster.restarts == 0 and container(cluster) == tuned, out

    untune(cluster)
    kept = [copy.deepcopy(cluster.get(*k)) for k in KEPT]
    code, out = run(ex.APP, ansible)
    assert code == 0, out
    assert cluster.restarts == 1 and container(cluster) == tuned
    assert [cluster.get(*k) for k in KEPT] == kept and not set(KEPT) & set(cluster.writes)

    code, out = run(ex.APP, ansible)
    assert code == 0 and cluster.restarts == 1, out

    cluster.pg_shown = {"max_locks_per_transaction": "64"}
    code, out = run(ex.APP, ansible)
    assert code != 0 and "max_locks_per_transaction is 64 but 256 was configured" in out, out
    assert cluster.restarts == 1 and not cluster.list("Pod")


def test_invalid_memory_stops_before_postgres(run, cluster):
    code, out = run({**FULL, "gitlab_install_postgres_memory_limit": "256Mi"})
    assert code != 0 and "at least 1Gi" in out, out
    assert not database(cluster) and not cluster.get(*KEPT[1])


def test_external_postgres_is_not_tuned(run, cluster):
    external = {**FULL, "gitlab_install_database_provision": False, "gitlab_install_postgres_host": "db.example.test",
                "gitlab_install_postgres_password": "SYNTHETIC-db", "gitlab_install_postgres_memory_request": "8Gi"}
    code, out = run(external)
    assert code == 0, out
    code, out = run(external)
    assert code == 0, out
    assert not database(cluster) and not cluster.checks and cluster.restarts == 0
    assert "Verified PostgreSQL settings" not in out


@pytest.mark.parametrize("ansible", ex.VERSIONS)
def test_failed_migration_reports_the_error_and_keeps_the_job(run, cluster, ansible):
    cluster.on_apply = migrating(cluster, restarts=3)
    code, out = run(FULL, ansible)
    assert code != 0, out
    for text in ("GitLab database migration failed", "ERROR:  out of shared memory", "ran out of lock space",
                 f"oc delete job {JOB} -n {ex.NS}"):
        assert text in out, out
    assert cluster.get("Job", JOB) and ("Job", JOB) not in cluster.writes

    # Tuning is reconciled while the failing Job stays in place.
    untune(cluster)
    code, out = run(ex.APP, ansible)
    assert code != 0 and cluster.restarts == 1 and cluster.get("Job", JOB), out


def test_active_migration_is_awaited(run, cluster):
    cluster.on_apply = migrating(cluster)
    code, out = run(FULL)
    assert code != 0 and f"Migration Job {JOB} is running" in out and "still active" in out, out
    assert "webservice (not created yet)" in out

    untune(cluster)
    code, out = run(ex.APP)
    assert code != 0 and "Wait for the migration to finish" in out and cluster.restarts == 0, out

    # The migration finishes while ADO waits.
    cluster.objects.pop(("Job", JOB))
    cluster.objects.pop(("Pod", JOB + "-x"))
    polls = []

    def finish():
        polls.append(1)
        if len(polls) == 2:
            cluster.get("GitLab", "gitlab")["status"] = {"phase": "Running"}
            for spec in ex.WORKLOADS:
                cluster.put(ex.workload(*spec))
            cluster.on_poll = None

    def start(cr):
        migrating(cluster)(cr)
        cluster.on_poll = finish
    cluster.on_apply = start
    code, out = run(ex.APP)
    assert code == 0 and len(polls) == 2 and cluster.restarts == 1, out


def test_running_phase_without_ready_workloads_is_not_success(run, cluster):
    def apply(cr):
        cluster.get("Deployment", "gitlab-webservice-default")["status"]["availableReplicas"] = 0
    cluster.on_apply = apply
    code, out = run(FULL)
    assert code != 0 and "gitlab-webservice-default (0/1 ready)" in out, out
