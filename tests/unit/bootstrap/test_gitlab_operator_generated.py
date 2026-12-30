"""Generated GitLab operator settings for Using AAP and Without AAP."""

from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harness = _load("acs_generate_harness", HERE / "test_acs_operator_readiness_playbook.py")
execution = _load("gitlab_execution", HERE.parent / "roles/test_gitlab_operator_playbook.py")
tls = _load("gitlab_s3_tls", HERE.parent / "plugins/test_gitlab_s3_tls.py")
cluster = execution.cluster
# With two extra runtimes, AAP uses the first and Without AAP uses the second.
RUNTIMES = dict(zip((True, False), execution.VERSIONS[1:]))

PLAYBOOK = execution.PLAYBOOK
ENV = "gitlab_op"
pytestmark = pytest.mark.skipif(not harness.ANSIBLE, reason="ansible-playbook not installed")


def run_generated(work, cluster, repo, using_aap):
    runtime = RUNTIMES.get(using_aap, harness.ANSIBLE)
    code, out = execution.run_playbook(work, cluster, repo, ENV, ansible=runtime)
    assert code == 0, out
    return out


def generate(work: Path, using_aap: bool, gitlab: dict) -> Path:
    preflight = harness._preflight(using_aap=using_aap)
    preflight["environment"] = ENV
    preflight["git"]["overrides"] = {"job_and_workflow_templates": True}
    preflight["component_apps"]["openshift"] = ["gitlab"]
    preflight["component_config"] = {"gitlab": gitlab}
    try:
        harness._run_generate(work, preflight)
    except AssertionError as error:
        # The shared harness expects the ACS playbook after a successful run.
        if "generated ACS playbook missing" not in str(error):
            raise
    repo = work / "repo"
    assert (repo / PLAYBOOK).is_file()
    return repo


@pytest.fixture
def work():
    # Generation refuses /tmp, so use a scratch directory in the user cache.
    base = Path.home() / ".cache" / "ado-gitlab-generate-tests"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(dir=base))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _vars(repo: Path) -> dict:
    return yaml.safe_load((repo / f"group_vars/all/{ENV}/vars_gitlab.yml").read_text())


@pytest.mark.parametrize("using_aap", [False, True])
def test_generated_operator_only_run(work, cluster, using_aap):
    cluster.catalog = "mirror-catalog"
    repo = generate(work, using_aap, {
        "operator_version": "3.0.0",
        "operator_catalog_source": "mirror-catalog",
        "operator_catalog_channel": "stable",
        "operator_only": True,
    })
    values = _vars(repo)
    assert values["gitlab_install_operator_requested_version"] == "3.0.0"
    assert values["gitlab_install_operator_catalog"] == "mirror-catalog"
    assert values["gitlab_install_operator_channel"] == "stable"
    assert values["gitlab_install_operator_only"] is True
    assert values["gitlab_install_chart_version"] == "auto"
    if using_aap:
        template = repo / "configs/job_templates/ado-gitlab-deploy-and-configure-bootstrap.jt.yml"
        assert PLAYBOOK in template.read_text()
    else:
        plan = json.loads((repo / "component-run-plan.json").read_text())
        assert PLAYBOOK in [step["playbook"] for step in plan["steps"]]
    out = run_generated(work, cluster, repo, using_aap)
    assert "GitLab Operator 3.0.0 is ready" in out
    assert execution.kinds(cluster) <= {"Namespace", "OperatorGroup", "Subscription", "Approve"}


@pytest.mark.parametrize("using_aap", [False, True])
def test_generated_full_install(work, cluster, using_aap):
    cluster.storage_classes.append(execution.storage_class("shared", "nfs.csi.k8s.io"))
    ca = tls.make_ca(work)[1].read_text().strip()
    repo = generate(work, using_aap, {
        "root_password": "SYNTHETIC-gitlab-root",
        "object_storage_tls_verify": False,
        "object_storage_replacement": "replace",
        "object_storage_ca_cert": ca,
        "storage": "block",
        "postgres_storage": "shared",
        "redis_storage_class": "shared",
        "postgres_image": "registry.redhat.io/rhel9/postgresql-15:latest",
        "postgres_reset_data": True,
        "chart_version": "10.6.5",
        "object_storage_endpoint": "https://s3.example.test",
        "object_storage_access_key": "access",
        "object_storage_secret_key": "SYNTHETIC-s3",
    })
    values = _vars(repo)
    assert values["gitlab_install_operator_requested_version"] == "latest"
    assert values["gitlab_install_operator_only"] is False
    assert values["gitlab_install_chart_version"] == "10.6.5"
    assert values["gitlab_install_object_storage_endpoint"] == "https://s3.example.test"
    run_generated(work, cluster, repo, using_aap)
    chart = execution.chart(cluster)
    assert chart["version"] == "10.6.5"
    assert values["gitlab_install_object_storage_tls_verify"] is False
    assert values["gitlab_install_object_storage_ca_cert"] == ca
    assert chart["values"]["global"]["certificates"]["customCAs"][0]["configMap"] == "gitlab-s3-ca"
    assert cluster.get("ConfigMap", "gitlab-s3-ca")["data"]["s3-ca.crt"] == ca
    assert chart["values"]["global"]["initialRootPassword"]["secret"] == "gitlab-root-password-secret"
    assert "postgresql-18:" in json.dumps(cluster.get("Deployment", "gitlab-postgresql"))
    assert "postgres_reset_data" not in json.dumps(values)
    hosts = chart["values"]["global"]["hosts"]
    assert hosts["kas"]["name"] == "kas." + hosts["gitlab"]["name"].split(".", 1)[1]
    assert values["gitlab_install_storage_class"] == "block"
    assert values["gitlab_install_allow_unsupported_nfs"] is False
    assert values["gitlab_install_postgres_storage_class"] == "shared"
    assert values["gitlab_install_redis_storage_class"] == "shared"
    assert chart["values"]["gitlab"]["gitaly"]["persistence"]["storageClass"] == "block"
    assert {c["spec"]["storageClassName"] for c in cluster.list("PersistentVolumeClaim")} == {"shared"}
    assert chart["values"]["global"]["gatewayApi"]["enabled"] is False
    assert chart["values"]["global"]["ingress"]["enabled"] is True
    assert values["gitlab_install_object_storage_replacement"] == "replace"
    cluster.leave_unfinished()
    assert "Replacing object storage" in run_generated(work, cluster, repo, using_aap)
    replaced = execution.chart(cluster)["values"]["global"]
    assert replaced["appConfig"]["object_store"]["connection"]["secret"].startswith("gitlab-object-storage-")
    [trusted] = replaced["certificates"]["customCAs"]
    assert cluster.get("ConfigMap", trusted["configMap"])["data"]["s3-ca.crt"] == ca
    assert cluster.get("ConfigMap", "gitlab-s3-ca")
    del cluster.objects[("PersistentVolumeClaim", "gitlab-object-storage")]
    container = cluster.get("Deployment", "gitlab-postgresql")["spec"]["template"]["spec"]["containers"][0]
    container["image"] = "registry.redhat.io/rhel9/postgresql-15:latest"
    cluster.writes.clear()
    code, out = execution.run_playbook(work, cluster, repo, ENV, ansible=RUNTIMES.get(using_aap, harness.ANSIBLE))
    assert code != 0 and "is version 15" in out, out
    assert execution.kinds(cluster) <= {"Namespace"}


@pytest.mark.parametrize("using_aap", [False, True])
def test_generated_nfs_override(work, cluster, using_aap):
    cluster.storage_classes.append(execution.storage_class("shared", "nfs.csi.k8s.io"))
    repo = generate(work, using_aap, {
        "root_password": "SYNTHETIC-gitlab-root",
        "storage": "shared",
        "allow_unsupported_nfs": True,
        "object_storage_endpoint": "https://s3.example.test",
        "object_storage_access_key": "access",
        "object_storage_secret_key": "SYNTHETIC-s3",
    })
    assert _vars(repo)["gitlab_install_allow_unsupported_nfs"] is True
    assert "Using NFS StorageClass shared" in run_generated(work, cluster, repo, using_aap)
    persistence = execution.chart(cluster)["values"]["gitlab"]["gitaly"]["persistence"]
    assert persistence["enabled"] is True and persistence["storageClass"] == "shared"


@pytest.mark.parametrize("using_aap", [False, True])
def test_generated_postgres_tuning_and_migration_failure(work, cluster, using_aap):
    repo = generate(work, using_aap, {
        "root_password": "SYNTHETIC-gitlab-root",
        "storage": "block",
        "object_storage_endpoint": "https://s3.example.test",
        "object_storage_access_key": "access",
        "object_storage_secret_key": "SYNTHETIC-s3",
    })
    assert "Verified PostgreSQL settings" in run_generated(work, cluster, repo, using_aap)
    container = cluster.get("Deployment", "gitlab-postgresql")["spec"]["template"]["spec"]["containers"][0]
    assert execution.postgres_settings(cluster.get("Deployment", "gitlab-postgresql"))["max_locks_per_transaction"] == "256"
    del container["args"], container["resources"]
    container["command"][2] = container["command"][2].replace(' "$@"', "")
    run_generated(work, cluster, repo, using_aap)
    run_generated(work, cluster, repo, using_aap)
    assert cluster.restarts == 1

    def fail(cr):
        cr["status"] = {"phase": "Preparing"}
        cluster.put(execution.workload("Job", "gitlab-migrations-abc1234", "migrations", failed=7, conditions=[
            {"type": "Failed", "status": "True", "reason": "BackoffLimitExceeded", "message": "Job has reached the specified backoff limit"}]))
        pod = cluster.put(execution.obj("Pod", "migration-x", status={"phase": "Failed", "containerStatuses": [
            {"name": "migrations", "restartCount": 6, "state": {"terminated": {"exitCode": 1, "reason": "Error"}}}]}))
        pod["metadata"]["labels"] = {"job-name": "gitlab-migrations-abc1234"}
        cluster.logs[("migration-x", False)] = "psql:/srv/gitlab/db/structure.sql:59105: ERROR:  out of shared memory\n"
    cluster.on_apply = fail
    code, out = execution.run_playbook(work, cluster, repo, ENV, ansible=RUNTIMES.get(using_aap, harness.ANSIBLE))
    assert code != 0 and "BackoffLimitExceeded" in out and "out of shared memory" in out, out
    assert cluster.get("Job", "gitlab-migrations-abc1234")
