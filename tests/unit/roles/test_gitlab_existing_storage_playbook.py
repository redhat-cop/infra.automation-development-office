"""Reruns against an installed GitLab: storage validation and node diagnostics."""

import base64
import copy
import importlib.util
import subprocess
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


@pytest.mark.parametrize("ansible,version", [(ex.VERSIONS[0], {}), (ex.VERSIONS[-1], {**ex.pin("3.0.0"), "gitlab_install_chart_version": "9.11.4"})])
def test_s3_tls_settings_are_applied_and_kept(run, cluster, tmp_path, ansible, version):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(tmp_path / "k"),
                    "-out", str(tmp_path / "c"), "-days", "2", "-subj", "/CN=test-ca"], check=True, capture_output=True)
    ca = (tmp_path / "c").read_text().strip()

    def read(key, name="config"):
        return base64.b64decode(cluster.get(*key)["data"][name]).decode()

    code, out = run({**FULL, **version, "gitlab_install_object_storage_tls_verify": False, "gitlab_install_object_storage_ca_cert": ca}, ansible)
    assert code == 0 and "still verifies" in out, out
    check = ("Secret", "gitlab-bucket-ensure")
    assert read(check, "S3_TLS_VERIFY") == "false" and read(check, "S3_CA_CERT") == ca
    assert "skipverify: true" in read(REG) and "check_ssl_certificate = False" in read(BACKUP)
    assert "https://s3.example.test" in read(CONN, "connection")
    trusted = ex.chart(cluster)["values"]["global"]["certificates"]
    assert trusted == {"customCAs": [{"configMap": "gitlab-s3-ca", "keys": ["s3-ca.crt"]}]}
    cluster.writes.clear()
    code, out = run(ex.APP, ansible)
    assert code == 0, out
    assert read(check, "S3_CA_CERT") == ca and ("ConfigMap", "gitlab-s3-ca") not in cluster.writes
    assert ex.chart(cluster)["values"]["global"]["certificates"] == trusted


@pytest.mark.parametrize("ansible,version", [(ex.VERSIONS[0], {}), (ex.VERSIONS[-1], {**ex.pin("3.0.0"), "gitlab_install_chart_version": "9.11.4"})])
def test_authorized_replacement_of_unused_storage(run, cluster, ansible, version):
    replace = {**FULL, **version, "gitlab_install_object_storage_replacement": "replace"}
    code, out = run({**replace}, ansible)  # A fresh install ignores the setting.
    assert code == 0, out
    code, out = run({**replace, "gitlab_install_object_storage_endpoint": "https://other.example.test"}, ansible)
    assert code != 0 and "administrator must migrate" in out, out

    cluster.leave_unfinished()
    before = {k: copy.deepcopy(v) for k, v in cluster.objects.items()}
    for values, message in [
        ({**FULL, **version}, "requires a migration"),
        ({**replace, "gitlab_install_object_storage_replacement": "review"}, "not authorized"),
    ]:
        code, out = run(values, ansible)
        assert code != 0 and message in out, out
    cluster.forbidden = "statefulsets"
    code, out = run(replace, ansible)
    assert code != 0 and "could not list statefulsets" in out, out
    cluster.forbidden = ""
    cluster.s3_up = False
    code, out = run(replace, ansible)
    assert code != 0 and "left unchanged" in out, out
    cluster.s3_up = True
    assert cluster.get("GitLab", "gitlab") == before[("GitLab", "gitlab")]
    assert not [n for k, n in cluster.writes if k == "Secret" and n != "gitlab-bucket-ensure"]

    code, out = run(replace, ansible)
    assert code == 0 and "Replacing object storage http://gitlab-minio:9000" in out, out
    values = ex.chart(cluster)["values"]
    new = values["global"]["appConfig"]["object_store"]["connection"]["secret"]
    assert new.startswith("gitlab-object-storage-")
    assert values["registry"]["storage"]["secret"].startswith("gitlab-registry-storage-")
    assert "https://s3.example.test" in base64.b64decode(cluster.get("Secret", new)["data"]["connection"]).decode()
    for key in (CONN, REG, BACKUP, ("Deployment", "gitlab-minio"), ("PersistentVolumeClaim", "gitlab-object-storage")):
        assert cluster.get(*key) == before[key]

    cluster.writes.clear()
    code, out = run(replace, ansible)
    assert code == 0 and "Keeping the installed" in out, out
    assert ex.chart(cluster)["values"]["global"]["appConfig"]["object_store"]["connection"]["secret"] == new
