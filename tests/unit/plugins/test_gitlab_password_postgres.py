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
    done = subprocess.run(["helm", "template", "gitlab", str(archive), "-n", "gitlab-system", "-f", str(file)],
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
    old = deployment(gl.LEGACY_POSTGRES_IMAGE)
    kept = plan(existing_cr=build("10.7.0"), deployment=old, pvc=True)
    assert kept["mode"] == "keep" and kept["image"] == gl.LEGACY_POSTGRES_IMAGE
    assert not plan(existing_cr=build("10.7.0"), deployment=old, image="x/postgresql-18:1")["ok"]
    assert not plan(deployment=old)["ok"]
    assert not plan(pvc=True)["ok"]
    assert plan(statefulset=True)["mode"] == "keep"
    assert plan("9.0.0", legacy=True)["image"] == gl.LEGACY_POSTGRES_IMAGE


def test_external_plan():
    ext = plan(provision=False, host="db.example.test:5433", has_password=True)
    assert (ext["mode"], ext["host"], ext["port"]) == ("external", "db.example.test", 5433)
    assert not plan(provision=False, host="db.example.test")["ok"]
    cr = build("10.7.0", postgres_host="db.example.test", postgres_port=5433)
    assert plan(provision=False, host="db.example.test:5433", existing_cr=cr)["mode"] == "keep"
    assert not plan(existing_cr=cr)["ok"]


@pytest.mark.parametrize("version,chart,ok", [
    ("160004", "9.0.0", False), ("160005", "9.0.0", True), ("170009", "9.11.4", True), ("180000", "9.11.4", False),
    ("160010", "10.0.0", False), ("170000", "10.0.0", True), ("180001", "10.7.0", True), ("190000", "10.7.0", False),
    ("", "10.7.0", False),
])
def test_external_versions(version, chart, ok):
    assert gl.gitlab_postgres_version_check(version, chart)["ok"] is ok
