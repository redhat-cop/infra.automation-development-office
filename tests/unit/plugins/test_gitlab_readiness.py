"""GitLab migration and workload readiness."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("gitlab_readiness", ROOT / "plugins/module_utils/gitlab_readiness.py")
gl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gl)

UID = "0a1b2c3d-0000-0000-0000-000000000e1d"
JOB = "gitlab-migrations-dbfc174-e1d-2"
LOG = """WARNING: Problem accessing main database (gitlabhq_production). Confirm username, password, and permissions.
{"component": "gitlab","severity":"INFO","message":"ready"}
Running db:schema:load rake task
psql:/srv/gitlab/db/structure.sql:59105: ERROR:  out of shared memory
HINT:  You might need to increase "max_locks_per_transaction".
rake aborted!
failed to execute:
psql --set ON_ERROR_STOP=1 --single-transaction --file /srv/gitlab/db/structure.sql gitlabhq_production

/srv/gitlab/lib/tasks/gitlab/db.rake:231:in `configure_database'
Tasks: TOP => db:schema:load
(See full trace by running task with --trace)
"""


def item(name, app, status, **spec):
    return {"metadata": {"name": name, "labels": {"app": app, "release": "gitlab"}, "creationTimestamp": "2026-01-01T00:00:00Z"},
            "spec": spec, "status": status}


def migration_pod(restarts=0, state=None, job=JOB):
    entry = {"name": "migrations", "restartCount": restarts, "state": state or {"running": {}},
             "lastState": {"terminated": {"exitCode": 1, "reason": "Error"}} if restarts else {}}
    pod = item(job + "-x", "migrations", {"phase": "Running", "containerStatuses": [entry]})
    pod["metadata"]["labels"]["job-name"] = job
    return pod


def cluster(phase="Running", job=None, pods=(), generation=2, observed=2):
    done = {"replicas": 1, "updatedReplicas": 1, "availableReplicas": 1}
    return {"cr": {"metadata": {"name": "gitlab", "uid": UID, "generation": generation}, "spec": {"chart": {"values": {}}},
                   "status": {"phase": phase, "conditions": [{"type": "Available", "status": "True", "observedGeneration": observed}]}},
            "jobs": {"items": [job or item(JOB, "migrations", {"succeeded": 1})]},
            "pods": {"items": list(pods)},
            "deployments": {"items": [item("gitlab-webservice-default", "webservice", dict(done), replicas=1),
                                      item("gitlab-sidekiq-all-in-1-v2", "sidekiq", dict(done), replicas=1)]},
            "statefulsets": {"items": [item("gitlab-gitaly", "gitaly", dict(done), replicas=1)]}}


def test_ready_requires_every_workload():
    state = cluster()
    assert gl.gitlab_readiness({k: json.dumps(v) for k, v in state.items()})["state"] == "ready"
    state["deployments"]["items"][0]["status"]["availableReplicas"] = 0
    del state["statefulsets"]["items"][0]
    result = gl.gitlab_readiness(state)
    assert result["state"] == "waiting"
    assert result["pending"] == ["gitlab-webservice-default (0/1 ready)", "gitaly (not created yet)"]
    assert "could not read jobs" in gl.gitlab_readiness({**cluster(), "jobs": None})["summary"]
    assert gl.gitlab_readiness(cluster(observed=1))["state"] == "waiting"
    assert gl.gitlab_readiness({})["state"] == "waiting"


def test_active_and_retrying_migrations_keep_waiting():
    job = item(JOB, "migrations", {"active": 1, "startTime": "2026-01-01T00:00:00Z"})
    result = gl.gitlab_readiness(cluster("Preparing", job, [migration_pod()]))
    assert result["state"] == "waiting" and result["migration"]["state"] == "active"
    assert "still active" in gl.gitlab_migration_report(result, "", "ns")
    result = gl.gitlab_readiness(cluster("Preparing", job, [migration_pod(1)]))
    assert result["state"] == "waiting" and result["migration"]["state"] == "retrying"
    assert "out of shared memory" in gl.gitlab_migration_report(result, LOG, "ns")
    unlimited = {**cluster("Preparing", job, [migration_pod(5)]), "max_failures": 0}
    assert gl.gitlab_readiness(unlimited)["state"] == "waiting"


def test_failed_migration_is_explained():
    job = item(JOB, "migrations", {"active": 1})
    result = gl.gitlab_readiness(cluster("Preparing", job, [migration_pod(3)]))
    assert result["state"] == "failed" and result["migration"]["previous"] is True
    report = gl.gitlab_migration_report(result, LOG, "ns")
    for text in ("ERROR:  out of shared memory", 'increase "max_locks_per_transaction"', "Tasks: TOP => db:schema:load",
                 "ran out of lock space", f"oc logs {JOB}-x -c migrations -n ns --previous", f"oc delete job {JOB} -n ns"):
        assert text in report
    assert "db.rake" not in report and "WARNING" not in report


def test_terminal_job_failure_without_pods():
    job = item(JOB, "migrations", {"failed": 1, "conditions": [
        {"type": "Failed", "status": "True", "reason": "DeadlineExceeded", "message": "Job was active longer than specified deadline"}]})
    result = gl.gitlab_readiness(cluster("Preparing", job))
    assert result["state"] == "failed" and result["migration"]["final"]
    report = gl.gitlab_migration_report(result, "", "ns")
    assert "DeadlineExceeded" in report and "could not read an error" in report and "grep -h -A1 ERROR" in report


def test_job_from_an_earlier_generation_is_ignored():
    old = item("gitlab-migrations-dbfc174-e1d-1", "migrations", {"failed": 7, "conditions": [{"type": "Failed", "status": "True"}]})
    result = gl.gitlab_readiness(cluster("Preparing", old))
    assert result["state"] == "waiting" and result["migration"]["state"] == "missing"


def test_migration_errors_hide_secrets():
    log = ('rake aborted!\nPG::ConnectionBad: connection to postgres://gitlab:hunter2@db/x failed password=hunter2\n'
           'Caused by:\nActiveRecord::NoDatabaseError: token: glpat-abc\n')
    text = " ".join(gl.gitlab_migration_errors(log))
    assert "PG::ConnectionBad" in text and "NoDatabaseError" in text and "hunter2" not in text and "glpat" not in text
    assert gl.gitlab_migration_errors("starting\nsomething odd happened\n") == ["starting", "something odd happened"]


def test_wait_polls_until_settled_and_reads_the_failed_log():
    job = item(JOB, "migrations", {"active": 1})
    states = [cluster("Preparing", job, [migration_pod()]), cluster("Preparing", job, [migration_pod(3)])]
    calls = []

    def get(path):
        calls.append(path)
        if "/log?" in path:
            return LOG
        if "/gitlabs/" in path:
            get.state = states.pop(0)
            return json.dumps(get.state["cr"])
        return json.dumps(get.state[path.rsplit("/", 1)[1]])

    result = gl.wait(get, "ns", 5, 0, 3)
    assert result["state"] == "failed" and "out of shared memory" in result["report"]
    assert calls[-1].endswith("previous=true")
    assert gl.wait(lambda path: None, "ns", 1, 0, 3)["state"] == "waiting"


def test_wait_keeps_the_error_after_the_pod_is_removed():
    retrying = cluster("Preparing", item(JOB, "migrations", {"active": 1}), [migration_pod(1)])
    ended = cluster("Preparing", item(JOB, "migrations", {"failed": 1, "conditions": [
        {"type": "Failed", "status": "True", "reason": "BackoffLimitExceeded"}]}))
    states = [retrying, ended]

    def get(path):
        if "/log?" in path:
            return LOG
        if "/gitlabs/" in path:
            get.state = states.pop(0)
            return json.dumps(get.state["cr"])
        return json.dumps(get.state[path.rsplit("/", 1)[1]])

    report = gl.wait(get, "ns", 5, 0, 0)["report"]
    assert "BackoffLimitExceeded" in report and "out of shared memory" in report
