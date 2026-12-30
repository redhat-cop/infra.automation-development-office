"""Root password and PostgreSQL handling through the real GitLab playbook."""

import base64
import copy
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("execution", Path(__file__).with_name("test_gitlab_operator_playbook.py"))
ex = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ex)
cluster, run, pytestmark = ex.cluster, ex.run, ex.pytestmark
FULL = {**ex.APP, **ex.S3}
EXTERNAL = {**FULL, "gitlab_install_database_provision": False, "gitlab_install_postgres_host": "db.example.test:5433",
            "gitlab_install_postgres_password": "SYNTHETIC-db"}


def secret(cluster, name, key):
    return base64.b64decode(cluster.get("Secret", name)["data"][key]).decode()


def container(cluster):
    return cluster.get("Deployment", "gitlab-postgresql")["spec"]["template"]["spec"]["containers"][0]


@pytest.mark.parametrize("ansible", ex.VERSIONS)
def test_new_install_then_rerun_preserves_everything(run, cluster, ansible):
    code, out = run(FULL, ansible)
    assert code == 0, out
    values = ex.chart(cluster)["values"]["global"]
    assert values["initialRootPassword"] == {"secret": "gitlab-root-password-secret", "key": "password"}
    assert "postgresql-18:" in container(cluster)["image"]
    assert values["gatewayApi"]["enabled"] is False and values["ingress"]["enabled"] is True
    # Simulate an install from an earlier release.
    del values["initialRootPassword"]
    del values["gatewayApi"]
    del values["ingress"]["enabled"]
    container(cluster)["image"] = "registry.redhat.io/rhel9/postgresql-15:latest"
    keys = [("Deployment", "gitlab-postgresql"), ("PersistentVolumeClaim", "gitlab-postgresql"),
            ("Secret", "gitlab-db-secret"), ("Secret", "gitlab-root-password-secret")]
    before = [copy.deepcopy(cluster.get(*k)) for k in keys]
    cluster.writes.clear()
    code, out = run(ex.APP, ansible)
    assert code != 0 and "is version 15" in out and "outside ADO" in out, out
    assert ex.kinds(cluster) <= {"Namespace"}
    assert [cluster.get(*k) for k in keys] == before
    # The administrator upgrades the database outside ADO.
    container(cluster)["image"] = "mirror.example.test/postgresql:17.6"
    before = [copy.deepcopy(cluster.get(*k)) for k in keys]
    # A reset flag left in an older configuration is ignored.
    code, out = run({"root_password": "SYNTHETIC-other", "gitlab_install_postgres_reset_data": True}, ansible)
    assert code == 0, out
    assert "initialRootPassword" not in ex.chart(cluster)["values"]["global"]
    assert ex.chart(cluster)["values"]["global"]["gatewayApi"]["installEnvoy"] is False
    assert not set(keys) & set(cluster.writes)
    assert [cluster.get(*k) for k in keys] == before
    assert "SYNTHETIC" not in out


@pytest.mark.parametrize("ansible", ex.VERSIONS)
def test_external_postgres_is_validated_and_connected(run, cluster, ansible):
    cluster.pg_version = "160010"
    code, out = run(EXTERNAL, ansible)
    assert code != 0 and "supports PostgreSQL 17.x through 18.x" in out, out
    assert "SYNTHETIC" not in out
    assert ex.kinds(cluster) <= {"Namespace", "OperatorGroup", "Subscription", "Pod", "Secret"}
    assert not cluster.list("Secret") and not cluster.list("Pod")
    cluster.pg_version = "connection refused"
    code, out = run(EXTERNAL, ansible)
    assert code != 0 and "connection refused" in out, out
    assert "SYNTHETIC" not in out and not cluster.list("Secret") and not cluster.list("Pod")
    cluster.pg_version = "170006"
    code, out = run(EXTERNAL, ansible)
    assert code == 0, out
    psql = ex.chart(cluster)["values"]["global"]["psql"]
    assert (psql["host"], psql["port"]) == ("db.example.test", 5433)
    assert secret(cluster, "gitlab-db-secret", "POSTGRES_PASSWORD") == "SYNTHETIC-db"
    assert not cluster.list("Pod") and not cluster.get("Secret", "gitlab-postgres-check")
    assert "SYNTHETIC" not in out
    cluster.writes.clear()
    code, out = run({**EXTERNAL, "gitlab_install_postgres_password": "SYNTHETIC-new"}, ansible)
    assert code == 0, out
    assert ("Secret", "gitlab-db-secret") not in cluster.writes
    assert ("Secret", "gitlab-postgres-check") not in cluster.writes
    assert ex.chart(cluster)["values"]["global"]["psql"] == psql
    assert not cluster.list("Pod")
    cluster.writes.clear()
    cluster.pg_version = "150010"
    code, out = run(EXTERNAL, ansible)
    assert code != 0 and "Existing PostgreSQL is version 15.10" in out, out
    assert set(cluster.writes) - {("Namespace", ex.NS)} == {("Pod", "gitlab-postgres-check")}
    assert not cluster.list("Pod")


def test_incompatible_managed_image_stops_early(run, cluster):
    code, out = run({**FULL, "gitlab_install_postgres_image": "mirror.example.test/postgresql-16:1"})
    assert code != 0 and "is not compatible" in out, out
    assert ex.kinds(cluster) <= {"Namespace", "OperatorGroup", "Subscription"}


@pytest.mark.parametrize("ansible", ex.VERSIONS)
def test_gitaly_storage_is_independent_and_preserved(run, cluster, ansible):
    cluster.storage_classes = [ex.storage_class("shared", "nfs.csi.k8s.io", default=True),
                               ex.storage_class("block", "rbd.csi.ceph.com"),
                               ex.storage_class("fast", "rbd.csi.ceph.com")]
    code, out = run(FULL, ansible)
    assert code != 0 and "GitLab does not support Gitaly on NFS" in out, out
    assert ex.kinds(cluster) <= {"Namespace", "OperatorGroup", "Subscription"}
    code, out = run({**FULL, "gitlab_install_storage_class": "block", "gitlab_install_postgres_storage_class": "shared",
                     "gitlab_install_redis_storage_class": "shared"}, ansible)
    assert code == 0, out
    assert ex.chart(cluster)["values"]["gitlab"]["gitaly"]["persistence"]["storageClass"] == "block"
    assert {c["spec"]["storageClassName"] for c in cluster.list("PersistentVolumeClaim")} == {"shared"}
    pvc = copy.deepcopy(cluster.put(ex.obj("PersistentVolumeClaim", "repo-data-gitlab-gitaly-0", spec={"storageClassName": "block"})))
    code, out = run(ex.APP, ansible)
    assert code == 0, out
    cluster.writes.clear()
    code, out = run({**ex.APP, "gitlab_install_storage_class": "fast"}, ansible)
    assert code != 0 and "requires a migration" in out, out
    assert ex.kinds(cluster) <= {"Namespace"} and cluster.get("PersistentVolumeClaim", "repo-data-gitlab-gitaly-0") == pvc


@pytest.mark.parametrize("ansible", ex.VERSIONS)
def test_check_resources_and_credentials_stay_private(run, cluster, ansible):
    cluster.put(ex.obj("Pod", "gitlab-postgres-check"))  # Left by an interrupted run.
    cluster.pg_pod_rejected = True
    hidden = ["SYNTHETIC-db", base64.b64encode(b"SYNTHETIC-db").decode()]
    code, out = run(EXTERNAL, ansible, ("-vvv",))
    assert code != 0 and "pod rejected" in out, out
    assert not cluster.list("Pod") and not cluster.list("Secret")
    assert not [value for value in hidden if value in out]
    cluster.pg_pod_rejected = False
    code, out = run(EXTERNAL, ansible, ("-vvv",))
    assert code == 0, out
    assert not cluster.list("Pod") and not cluster.get("Secret", "gitlab-postgres-check")
    assert not [value for value in hidden if value in out]


@pytest.mark.parametrize("ansible,version", [(ex.VERSIONS[0], {}), (ex.VERSIONS[-1], {**ex.pin("3.0.0"), "gitlab_install_chart_version": "9.11.4"})])
def test_nfs_override_relaxes_only_the_gitaly_check(run, cluster, ansible, version):
    cluster.storage_classes = [ex.storage_class("shared", "nfs.csi.k8s.io"), ex.storage_class("other", "nfs.csi.k8s.io")]
    allow = {**FULL, **version, "gitlab_install_allow_unsupported_nfs": True}
    chosen = {**allow, "gitlab_install_storage_class": "shared"}
    for extra, message in [
        ({**chosen, "gitlab_install_allow_unsupported_nfs": False}, "GitLab does not support Gitaly on NFS"),
        (allow, "GitLab needs a StorageClass"),
        ({**ex.APP, **version, "gitlab_install_allow_unsupported_nfs": True, "gitlab_install_storage_class": "shared"}, "object storage"),
        ({**chosen, "gitlab_install_postgres_image": "mirror.example.test/postgresql-14:1"}, "is not compatible"),
    ]:
        code, out = run(extra, ansible)
        assert code != 0 and message in out, out
        assert ex.kinds(cluster) <= {"Namespace", "OperatorGroup", "Subscription", "Approve"}
    code, out = run(chosen, ansible)
    assert code == 0 and "Using NFS StorageClass shared" in out, out
    persistence = ex.chart(cluster)["values"]["gitlab"]["gitaly"]["persistence"]
    assert persistence == {"enabled": True, "size": "50Gi", "storageClass": "shared"}
    cluster.put(ex.obj("PersistentVolumeClaim", "repo-data-gitlab-gitaly-0", spec={"storageClassName": "shared"}))
    code, out = run(chosen, ansible)
    assert code == 0, out
    code, out = run({**chosen, "gitlab_install_storage_class": "other"}, ansible)
    assert code != 0 and "requires a migration" in out, out
