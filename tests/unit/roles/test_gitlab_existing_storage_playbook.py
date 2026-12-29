"""Reruns against an installed GitLab: storage validation and node diagnostics."""

import copy
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("execution", Path(__file__).with_name("test_gitlab_operator_playbook.py"))
ex = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ex)
cluster, run, pytestmark = ex.cluster, ex.run, ex.pytestmark
FULL = {**ex.APP, **ex.S3}
CONN, REG, BACKUP = (("Secret", n) for n in ("gitlab-object-storage", "gitlab-registry-storage", "gitlab-backup-storage"))


@pytest.mark.parametrize("ansible", ex.VERSIONS)
def test_rerun_validates_and_restores_storage(run, cluster, ansible):
    code, out = run(FULL, ansible)
    assert code == 0, out
    before = {k: copy.deepcopy(cluster.get(*k)) for k in (CONN, REG, BACKUP)}

    # Healthy: checked, nothing rewritten.
    cluster.writes.clear()
    code, out = run(ex.APP, ansible)
    assert code == 0, out
    assert ("Job", "gitlab-bucket-ensure") in cluster.writes
    assert not set(before) & set(cluster.writes)

    # Unavailable: stop before touching dependencies.
    cluster.s3_up = False
    cluster.writes.clear()
    code, out = run(ex.APP, ansible)
    assert code != 0 and "left unchanged" in out, out
    assert not ex.kinds(cluster) & {"Deployment", "GitLab"}
    code, out = run(ex.ONLY, ansible)
    assert code == 0, out
    cluster.s3_up = True

    # Missing connection Secret needs explicit, matching settings.
    del cluster.objects[CONN]
    code, out = run(ex.APP, ansible)
    assert code != 0 and "missing object storage Secret gitlab-object-storage" in out, out
    code, out = run({**FULL, "gitlab_install_object_storage_endpoint": "https://other.example.test"}, ansible)
    assert code != 0 and "requires a migration" in out, out
    cluster.writes.clear()
    code, out = run(FULL, ansible)
    assert code == 0, out
    assert set(before) & set(cluster.writes) == {CONN}
    assert cluster.get(*REG) == before[REG]
    assert "SYNTHETIC" not in out

    # Incomplete CR with no storage at all.
    for key in before:
        del cluster.objects[key]
    values = ex.chart(cluster)["values"]
    del values["global"]["appConfig"], values["registry"], values["gitlab"]["toolbox"]
    code, out = run(ex.APP, ansible)
    assert code != 0 and "Missing: endpoint URL" in out, out
    code, out = run(FULL, ansible)
    assert code == 0, out
    assert all(cluster.get(*k) for k in before)


def test_unhealthy_node_is_reported_and_pods_are_kept(run, cluster):
    code, out = run(FULL)
    assert code == 0, out
    cluster.put(ex.obj("Node", "worker-1", status={"conditions": [{"type": "Ready", "status": "Unknown"}]}))
    pod = cluster.put(ex.obj("Pod", "gitlab-gitaly-0", spec={"nodeName": "worker-1"}, status={"phase": "Running"}))
    pod["metadata"]["deletionTimestamp"] = "2026-01-01T00:00:00Z"
    cluster.writes.clear()
    code, out = run({**ex.APP, "gitlab_install_recover_stuck_pods": True})
    assert code != 0 and "gitlab-gitaly-0 (Terminating) on node worker-1" in out, out
    assert cluster.get("Pod", "gitlab-gitaly-0") and ex.kinds(cluster) <= {"Namespace"}
