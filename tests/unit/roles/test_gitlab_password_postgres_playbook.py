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
    # Simulate an install from an earlier release.
    del values["initialRootPassword"]
    container(cluster)["image"] = "registry.redhat.io/rhel9/postgresql-15:latest"
    keys = [("Deployment", "gitlab-postgresql"), ("PersistentVolumeClaim", "gitlab-postgresql"),
            ("Secret", "gitlab-db-secret"), ("Secret", "gitlab-root-password-secret")]
    before = [copy.deepcopy(cluster.get(*k)) for k in keys]
    cluster.writes.clear()
    code, out = run({"root_password": "SYNTHETIC-other"}, ansible)
    assert code == 0, out
    assert "initialRootPassword" not in ex.chart(cluster)["values"]["global"]
    assert not set(keys) & set(cluster.writes)
    assert [cluster.get(*k) for k in keys] == before
    assert "SYNTHETIC" not in out


@pytest.mark.parametrize("ansible", ex.VERSIONS)
def test_external_postgres_is_validated_and_connected(run, cluster, ansible):
    cluster.pg_version = "160010"
    code, out = run(EXTERNAL, ansible)
    assert code != 0 and "supports PostgreSQL 17.x through 18.x" in out, out
    assert ex.kinds(cluster) <= {"Namespace", "OperatorGroup", "Subscription", "Pod", "Secret"}
    assert not cluster.list("Secret") and not cluster.list("Pod")
    cluster.pg_version = "connection refused"
    code, out = run(EXTERNAL, ansible)
    assert code != 0 and "connection refused" in out, out
    cluster.pg_version = "170006"
    code, out = run(EXTERNAL, ansible)
    assert code == 0, out
    psql = ex.chart(cluster)["values"]["global"]["psql"]
    assert (psql["host"], psql["port"]) == ("db.example.test", 5433)
    assert secret(cluster, "gitlab-db-secret", "POSTGRES_PASSWORD") == "SYNTHETIC-db"
    assert "SYNTHETIC" not in out
    cluster.writes.clear()
    code, out = run({**EXTERNAL, "gitlab_install_postgres_password": "SYNTHETIC-new"}, ansible)
    assert code == 0, out
    assert ("Secret", "gitlab-db-secret") not in cluster.writes and "Pod" not in ex.kinds(cluster)
    assert ex.chart(cluster)["values"]["global"]["psql"] == psql


def test_incompatible_managed_image_stops_early(run, cluster):
    code, out = run({**FULL, "gitlab_install_postgres_image": "mirror.example.test/postgresql-16:1"})
    assert code != 0 and "is not compatible" in out, out
    assert ex.kinds(cluster) <= {"Namespace", "OperatorGroup", "Subscription"}
