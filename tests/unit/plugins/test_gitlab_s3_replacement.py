"""Replacing object storage on an installed GitLab."""

import base64
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("tls", Path(__file__).with_name("test_gitlab_s3_tls.py"))
tls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tls)
gl, base = tls.gl, tls.base
STUCK = {"phase": "Preparing", "conditions": [{"type": "Available", "status": "False"}]}


def item(name, created="2026-01-01T10:00:00Z"):
    return {"metadata": {"name": name, "creationTimestamp": created}}


def installed(chart="10.7.0", status=STUCK):
    cr = base.build(chart)
    cr["metadata"]["creationTimestamp"] = "2026-01-01T10:05:00Z"
    cr["status"] = status
    return cr


def inventory(**extra):
    lists = {name: [] for name in gl.USAGE_LISTS}
    lists["deployments"] = [item("gitlab-controller-manager"), item("gitlab-postgresql"), item("gitlab-minio")]
    lists["pods"] = [item("gitlab-redis-64dd5dc4c4-k2s7v"), item("gitlab-shared-secrets-1-abc")]
    lists["persistentvolumeclaims"] = [item("gitlab-postgresql"), item("gitlab-object-storage")]
    for name, more in extra.items():
        lists[name] = lists[name] + more
    return lists


def resolve(cr=None, lists=None, **extra):
    cr = cr or installed()
    old = gl.gitlab_object_storage_secrets({"endpoint": "http://gitlab-minio:9000", "access_key": "o", "secret_key": "o"})
    lookups = [{"item": s, "status": 200, "json": {"data": {s["key"]: base64.b64encode(old[s["document"]].encode()).decode()}}}
               for s in gl.gitlab_existing_object_storage(cr)["secrets"]]
    return gl.gitlab_resolve_object_storage({**tls.S3, "existing_cr": cr, "lookups": lookups, "replacement": "replace",
                                             "inventory": inventory() if lists is None else lists, **extra})


@pytest.mark.parametrize("chart", ["9.11.4", "10.7.0"])
def test_unused_install_gets_new_secrets(chart):
    result = resolve(installed(chart))
    assert result["ok"] and result["action"] == "replace" and result["check_buckets"]
    assert all(s["name"].startswith(gl.OBJECT_SECRETS[s["document"]][0] + "-") for s in result["secrets"])
    assert resolve(installed(chart))["secrets"] == result["secrets"]
    cr = base.build(chart, existing_cr=installed(chart), object_storage_refs=result["refs"], s3_replaced=True)
    assert gl.gitlab_existing_object_storage(cr)["refs"] == result["refs"]


@pytest.mark.parametrize("status,lists,expected", [
    ({"phase": "Running"}, None, "may hold data"),
    ({**STUCK, "version": "19.7.0"}, None, "already deployed"),
    (STUCK, inventory(statefulsets=[item("gitlab-gitaly")]), "gitlab-gitaly"),
    (STUCK, inventory(jobs=[item("gitlab-migrations-abc")]), "gitlab-migrations-abc"),
    (STUCK, inventory(persistentvolumeclaims=[item("repo-data-gitlab-gitaly-0")]), "repo-data"),
    ({}, None, "cannot tell"),
    (STUCK, {}, "could not list"),
    (STUCK, inventory(persistentvolumeclaims=[item("gitlab-postgresql", "2025-01-01T00:00:00Z")]), "older than"),
])
def test_used_or_unknown_install_needs_migration(status, lists, expected):
    result = resolve(installed(status=status), lists)
    assert not result["ok"] and expected in result["reason"] and "administrator must migrate" in result["reason"]
    assert not result["write"] and not result["secret_key"]


def test_external_database_is_unknown():
    cr = installed()
    base.values(cr)["psql"]["host"] = "db.example.test"
    assert gl.gitlab_usage(cr, inventory())["state"] == "unknown"


def test_replacement_needs_authorization():
    assert "not authorized" in resolve(replacement="review")["reason"]
    assert "requires a migration" in resolve(replacement="")["reason"]
    assert "not both" in resolve(keep_existing=True)["reason"]
    assert "must be empty" in resolve(replacement="yes")["reason"]


def test_replacement_does_not_inherit_the_old_ca(tmp_path):
    pem = tls.make_ca(tmp_path)[1].read_text()
    assert resolve(installed_ca_cert=pem)["ca_cert"] == ""
    old = base.build("10.7.0", s3_ca=True)
    assert "certificates" not in base.values(base.build("10.7.0", existing_cr=old, s3_replaced=True))
    new = base.build("10.7.0", existing_cr=old, s3_ca=True, s3_ca_configmap="gitlab-s3-ca-1234", s3_replaced=True)
    assert gl.gitlab_existing_object_storage(new)["ca_configmap"] == "gitlab-s3-ca-1234"
