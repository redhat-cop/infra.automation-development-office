"""GitLab root password reference and PostgreSQL compatibility."""

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("gl", ROOT / "plugins/filter/gitlab_install.py")
gl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gl)
REF = {"secret": "gitlab-root-password-secret", "key": "password"}


def build(chart, **extra):
    return gl.gitlab_build_cr({"hostname": "gitlab.example.test", "chart_version": chart, "storage_class": "block",
                               "chart9_external": True, "redis_secret": "gitlab-redis-secret", "replicas": 1, **extra})


def values(cr):
    return cr["spec"]["chart"]["values"]["global"]


@pytest.mark.parametrize("chart", ["9.11.4", "10.7.0"])
def test_root_password_reference(chart):
    cr = build(chart)
    assert values(cr)["initialRootPassword"] == REF
    assert build(chart, existing_cr=cr) == cr
    values(cr)["initialRootPassword"] = {"secret": "custom", "key": "k"}
    values(cr)["psql"]["username"] = "custom"
    assert build(chart, existing_cr=cr) == cr
    del values(cr)["initialRootPassword"]
    assert "initialRootPassword" not in values(build(chart, existing_cr=cr))


def render(chart, cr, tmp_path):
    charts = Path(os.environ.get("ADO_GITLAB_CHART_DIR", "/nonexistent"))
    archive = charts / f"gitlab-{chart}.tgz"
    if not shutil.which("helm") or not archive.is_file():
        pytest.skip("Set ADO_GITLAB_CHART_DIR to a directory with gitlab-<version>.tgz charts")
    file = tmp_path / "values.yaml"
    # The GitLab Operator supplies this default before rendering.
    file.write_text(yaml.safe_dump({"certmanager-issuer": {"email": "admin@example.com"}, **cr["spec"]["chart"]["values"]}))
    done = subprocess.run(["helm", "template", "gitlab", str(archive), "-n", "gitlab-system", "--kube-version", "1.31.0", "-f", str(file)],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    found = {}

    def walk(item):
        if isinstance(item, dict):
            secret = item.get("secret")
            if isinstance(secret, dict):
                for entry in secret.get("items") or []:
                    found[entry.get("path")] = (secret.get("name") or secret.get("secretName"), entry.get("key"))
            for child in item.values():
                walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)

    for doc in yaml.safe_load_all(done.stdout):
        walk(doc)
    return found, done.stdout


@pytest.mark.parametrize("chart", ["9.0.0", "9.11.4", "10.0.0", "10.7.0"])
def test_rendered_chart_uses_ado_secrets(chart, tmp_path):
    cr = build(chart, postgres_host="db.example.test", postgres_port=5433)
    found, text = render(chart, cr, tmp_path)
    assert found["migrations/initial_root_password"] == ("gitlab-root-password-secret", "password")
    assert "gitlab-gitlab-initial-root-password" not in text
    assert ("gitlab-db-secret", "POSTGRES_PASSWORD") in found.values()
    assert "db.example.test" in text and "5433" in text
    del values(cr)["initialRootPassword"]
    found, _ = render(chart, build(chart, existing_cr=cr), tmp_path)
    assert found["migrations/initial_root_password"][0] == "gitlab-gitlab-initial-root-password"


def deployment(image):
    return {"spec": {"template": {"spec": {"containers": [{"name": "postgres", "image": image}]}}}}


def plan(chart="10.7.0", **extra):
    return gl.gitlab_postgres_plan({"chart_version": chart, **extra})


def test_managed_defaults_and_overrides():
    assert "postgresql-16:" in plan("9.0.0")["image"]
    assert "postgresql-18:" in plan()["image"] and ":latest" not in plan()["image"]
    assert "postgresql-18:" in plan(image=gl.LEGACY_POSTGRES_IMAGE)["image"]
    assert plan(image="mirror.example.test/postgresql:17.6")["ok"]
    assert not plan(image="mirror.example.test/postgresql-16:1")["ok"]
    assert not plan("9.5.0", image="mirror.example.test/postgresql-18:1")["ok"]
    assert not plan("11.0.0")["ok"]


def test_existing_database_is_kept():
    image = "mirror.example.test/postgresql:17.6"
    kept = plan(existing_cr=build("10.7.0"), deployment=deployment(image), pvc=True)
    assert kept["mode"] == "keep" and kept["image"] == image and not kept["check"]
    assert not plan(existing_cr=build("10.7.0"), deployment=deployment(image), image="x/postgresql-18:1")["ok"]
    assert not plan(pvc=True)["ok"]
    assert plan(statefulset=deployment(image))["mode"] == "keep"


@pytest.mark.parametrize("chart,legacy,expected", [("9.0.0", True, 16), ("9.11.4", False, 16), ("10.0.0", False, 18), ("10.7.0", False, 18)])
def test_new_database_follows_the_chart(chart, legacy, expected):
    for image in ("", gl.LEGACY_POSTGRES_IMAGE):
        result = plan(chart, legacy=legacy, image=image)
        assert result["mode"] == "create" and gl.gitlab_postgres_image_version(result["image"]) == expected
    assert not plan(chart, legacy=legacy, image="x/postgresql-15:1")["ok"]
    assert not plan(chart, legacy=legacy, pvc=True)["ok"]


def test_retired_reset_setting_is_ignored():
    result = plan(deployment=deployment("x/postgresql:17.6"), pvc=True, reset=True)
    assert result["mode"] == "keep"
    assert not plan(deployment=deployment(gl.LEGACY_POSTGRES_IMAGE), reset=True)["ok"]


@pytest.mark.parametrize("kind", ["deployment", "statefulset"])
@pytest.mark.parametrize("chart,legacy", [("9.11.4", True), ("9.11.4", False), ("10.7.0", False)])
def test_incompatible_existing_database_fails(kind, chart, legacy):
    result = plan(chart, existing_cr=build(chart), legacy=legacy, pvc=True, **{kind: deployment(gl.LEGACY_POSTGRES_IMAGE)})
    assert not result["ok"] and result["mode"] == ""
    assert "is version 15" in result["reason"] and "outside ADO" in result["reason"]


def test_unreadable_existing_image_is_checked_live():
    result = plan(existing_cr=build("10.7.0"), deployment=deployment("mirror.example.test/db:stable"))
    assert result["check"]["existing"] and result["check"]["host"] == "gitlab-postgresql"
    assert result["check"]["image"] == "mirror.example.test/db:stable"
    assert "outside ADO" in gl.gitlab_postgres_version_check("150004", "10.7.0", True)["reason"]


def test_external_plan():
    ext = plan(provision=False, host="db.example.test:5433", has_password=True)
    assert (ext["mode"], ext["host"], ext["port"]) == ("external", "db.example.test", 5433)
    assert not plan(provision=False, host="db.example.test")["ok"]
    cr = build("10.7.0", postgres_host="db.example.test", postgres_port=5433)
    values(cr)["psql"]["password"] = {"secret": "custom", "key": "k"}
    kept = plan(provision=False, host="db.example.test:5433", existing_cr=cr)
    assert kept["mode"] == "keep"
    assert {k: kept["check"][k] for k in ("existing", "host", "port", "secret", "key")} == {
        "existing": True, "host": "db.example.test", "port": 5433, "secret": "custom", "key": "k"}
    assert not plan(existing_cr=cr)["ok"]


@pytest.mark.parametrize("version,chart,ok", [
    ("160004", "9.0.0", False), ("160005", "9.0.0", True), ("170009", "9.11.4", True), ("180000", "9.11.4", False),
    ("160010", "10.0.0", False), ("170000", "10.0.0", True), ("180001", "10.7.0", True), ("190000", "10.7.0", False),
    ("", "10.7.0", False),
])
def test_external_versions(version, chart, ok):
    assert gl.gitlab_postgres_version_check(version, chart)["ok"] is ok


CHARTS = ["9.0.0", "9.11.4", "10.0.0", "10.7.0"]
TLS_MODES = ["edge", "cert_manager", "existing_secret", "manual"]


def test_chart10_requires_ingress_instead_of_gateway_api():
    chart_values = build("10.7.0")["spec"]["chart"]["values"]
    assert gl.gitlab_validate_chart_values(chart_values, "10.7.0")["ok"]
    del chart_values["global"]["gatewayApi"]
    del chart_values["global"]["ingress"]["enabled"]
    assert len(gl.gitlab_validate_chart_values(chart_values, "10.7.0")["errors"]) == 2


@pytest.mark.parametrize("mode", TLS_MODES)
@pytest.mark.parametrize("chart", CHARTS)
def test_rendered_chart_uses_ingress_for_openshift_routes(chart, mode, tmp_path):
    _, text = render(chart, build(chart, tls_mode=mode, tls_secret_name="site-tls"), tmp_path)
    docs = [doc for doc in yaml.safe_load_all(text) if doc]
    assert not [doc["kind"] for doc in docs if "gateway" in doc["apiVersion"] or "cert-manager" in doc["apiVersion"]]
    assert not [doc["metadata"]["name"] for doc in docs
                if any(word in doc["metadata"]["name"] for word in ("envoy", "nginx-ingress-controller", "gateway"))]
    ingress = {doc["metadata"]["name"]: doc for doc in docs if doc["kind"] == "Ingress"}
    web = ingress["gitlab-webservice-default"]
    assert web["spec"]["rules"][0]["host"] == "gitlab.example.test"
    assert web["metadata"]["annotations"]["route.openshift.io/termination"] == "edge"
    assert web["spec"]["tls"][0]["secretName"] == ("gitlab-wildcard-tls" if mode == "edge" else "site-tls")
    kas = [doc for doc in docs if doc["kind"] == "Ingress" and "kas" in doc["metadata"]["name"]]
    assert [doc["metadata"]["name"] for doc in kas] == ["gitlab-kas"]
    assert kas[0]["spec"]["rules"][0]["host"] == "kas.example.test"
    assert kas[0]["metadata"]["annotations"]["route.openshift.io/termination"] == "edge"
    assert kas[0]["spec"]["tls"][0] == {"hosts": ["kas.example.test"], "secretName": web["spec"]["tls"][0]["secretName"]}
    assert "wss://kas.example.test" in text and "kas.example.com" not in text
    assert not [doc for doc in ingress.values() if doc["spec"]["rules"][0]["host"].endswith("example.com")]
    gitaly = next(doc for doc in docs if doc["kind"] == "StatefulSet" and doc["metadata"]["name"] == "gitlab-gitaly")
    claim = gitaly["spec"]["volumeClaimTemplates"][0]
    assert claim["metadata"]["name"] == "repo-data" and claim["spec"]["storageClassName"] == "block"


def test_gitaly_storage_plan():
    classes = [{"metadata": {"name": "default", "annotations": {"storageclass.kubernetes.io/is-default-class": "true"}}}]
    pvc = {"metadata": {"name": "repo-data-gitlab-gitaly-0"}, "spec": {"storageClassName": "block"}}

    def choose(**extra):
        return gl.gitlab_gitaly_storage_plan({"classes": classes, **extra})

    assert choose()["storage_class"] == "default"
    assert choose(requested="fast")["storage_class"] == "fast"
    assert choose(existing_cr=build("10.7.0"), pvc=pvc) == {"ok": True, "reason": "", "storage_class": "block", "keep_template": False}
    assert not choose(requested="fast", pvc=pvc)["ok"]
    unrecorded = build("10.7.0", keep_gitaly_template=True)
    assert "storageClass" not in values(unrecorded)
    assert choose(existing_cr=unrecorded, pvc=pvc) == {"ok": True, "reason": "", "storage_class": "block", "keep_template": True}
    nfs = {"metadata": {"name": "shared"}, "provisioner": "nfs.csi.k8s.io"}
    assert not gl.gitlab_storage_suitable(nfs, "gitaly")["ok"]
    assert gl.gitlab_storage_suitable(nfs, "redis")["ok"]


def test_nfs_override_for_gitaly():
    nfs = {"metadata": {"name": "shared"}, "provisioner": "nfs.csi.k8s.io"}
    for off in (False, None, "", "false", "no"):
        assert not gl.gitlab_storage_suitable(nfs, "gitaly", off)["ok"]
    for on in (True, "true"):
        allowed = gl.gitlab_storage_suitable(nfs, "gitaly", on)
        assert allowed["ok"] and allowed["unsupported_nfs"] and "does not support" in allowed["reason"]
    assert not gl.gitlab_storage_suitable({}, "gitaly", True)["ok"]
    block = {"metadata": {"name": "block"}, "provisioner": "rbd.csi.ceph.com"}
    assert gl.gitlab_storage_suitable(block, "gitaly", True) == gl.gitlab_storage_suitable(block, "gitaly")


@pytest.mark.parametrize("chart", ["9.0.0", "9.11.4", "10.0.0", "10.7.0"])
def test_rendered_gitaly_keeps_persistent_rwo_volume_on_nfs(chart, tmp_path):
    cr = build(chart, storage_class="nfs-csi", storage_size="40Gi")
    assert gl.gitlab_validate_chart_values(cr["spec"]["chart"]["values"], chart)["ok"]
    _, text = render(chart, cr, tmp_path)
    docs = [doc for doc in yaml.safe_load_all(text) if doc]
    gitaly = next(doc for doc in docs if doc["kind"] == "StatefulSet" and doc["metadata"]["name"] == "gitlab-gitaly")
    [claim] = gitaly["spec"]["volumeClaimTemplates"]
    assert claim["metadata"]["name"] == "repo-data"
    assert claim["spec"]["storageClassName"] == "nfs-csi"
    assert claim["spec"]["accessModes"] == ["ReadWriteOnce"]
    assert claim["spec"]["resources"]["requests"]["storage"] == "40Gi"
    volumes = gitaly["spec"]["template"]["spec"].get("volumes") or []
    assert "repo-data" not in [volume["name"] for volume in volumes]
