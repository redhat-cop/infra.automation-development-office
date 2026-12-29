"""GitLab install helpers build a CRD-valid chart-values resource."""

from __future__ import annotations

import base64
import importlib.util
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins/filter/gitlab_install.py"


def load():
    spec = importlib.util.spec_from_file_location("gitlab_install", PLUGIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_crd_spec_fields_chart_only():
    helper = load()
    crd = {
        "spec": {
            "versions": [
                {
                    "name": "v1beta1",
                    "schema": {
                        "openAPIV3Schema": {
                            "properties": {"spec": {"properties": {"chart": {}}}}
                        }
                    },
                }
            ]
        }
    }
    assert helper.gitlab_crd_spec_fields(crd) == ["chart"]


def test_build_cr_uses_chart_values_for_current_crd():
    helper = load()
    cr = helper.gitlab_build_cr({
        "hostname": "gitlab.apps.example.test",
        "chart_version": "10.7.0",
        "namespace": "gitlab-system",
        "storage_class": "ocs-storagecluster-ceph-rbd",
        "storage_size": "50Gi",
        "tls_mode": "edge",
        "crd_spec_fields": ["chart"],
        "postgres_host": "gitlab-postgresql",
        "redis_host": "gitlab-redis",
        "redis_secret": "gitlab-redis-secret",
    })
    assert set(cr["spec"].keys()) == {"chart"}
    values = cr["spec"]["chart"]["values"]
    assert values["global"]["hosts"]["gitlab"]["name"] == "gitlab.apps.example.test"
    assert values["nginx-ingress"]["enabled"] is False
    assert values["global"]["ingress"]["class"] == "none"
    assert values["gitlab"]["gitaly"]["persistence"]["enabled"] is True
    check = helper.gitlab_validate_chart_values(values, "10.7.0")
    assert check["ok"], check["errors"]


def test_chart_values_fail_without_buckets():
    helper = load()
    check = helper.gitlab_validate_chart_values({
        "nginx-ingress": {"enabled": False},
        "global": {
            "hosts": {"gitlab": {"name": "gitlab.apps.example.test"}},
            "ingress": {"class": "none"},
            "psql": {"host": "db", "password": {"secret": "gitlab-db-secret"}},
            "redis": {"host": "redis"},
            "appConfig": {"object_store": {"enabled": True, "connection": {"secret": "s", "key": "connection"}}},
        },
        "postgresql": {"install": False},
        "redis": {"install": False},
        "minio": {"enabled": False},
        "gitlab": {"gitaly": {"persistence": {"enabled": True}}},
    }, "10.7.0")
    assert check["ok"] is False
    assert any("bucket" in item for item in check["errors"])


def test_gitaly_rejects_nfs_storage():
    helper = load()
    result = helper.gitlab_storage_suitable(
        {"metadata": {"name": "nfs"}, "provisioner": "nfs.csi.k8s.io"},
        "gitaly",
    )
    assert result["ok"] is False


def test_default_storage_class_requires_one_default():
    helper = load()
    items = [
        {
            "metadata": {
                "name": "fast",
                "annotations": {"storageclass.kubernetes.io/is-default-class": "true"},
            }
        }
    ]
    assert helper.gitlab_default_storage_class(items) == "fast"


def test_sanitize_pod_status_omits_spec():
    helper = load()
    summary = helper.gitlab_sanitize_pod_status([
        {
            "metadata": {"name": "gitlab-redis-0"},
            "spec": {"containers": [{"env": [{"name": "REDIS_PASSWORD", "value": "secret"}]}]},
            "status": {
                "phase": "Pending",
                "containerStatuses": [
                    {"state": {"waiting": {"reason": "ImagePullBackOff", "message": "pull failed"}}}
                ],
            },
        }
    ])
    assert summary[0]["reason"] == "ImagePullBackOff"
    assert "secret" not in str(summary)


S3 = {"endpoint": "https://s3.example.test", "access_key": "AKIA", "secret_key": "s3cr3t"}


def secret(**values):
    return {"data": {k: base64.b64encode(v.encode()).decode() for k, v in values.items()}}


def installed(**overrides):
    helper = load()
    cr = helper.gitlab_build_cr({"hostname": "gitlab.example.test", "chart_version": "10.6.5"})
    connection = (
        "provider: AWS\nregion: us-east-1\naws_access_key_id: old\n"
        "aws_secret_access_key: oldsecret\nendpoint: http://gitlab-object-storage:9000\n"
        "path_style: true\n"
    )
    return {"existing_cr": cr, "connection_secret": secret(connection=connection), **overrides}


def test_new_install_requires_existing_s3():
    result = load().gitlab_resolve_object_storage({})
    assert result["ok"] is False
    assert "does not replace S3" in result["reason"]
    assert "endpoint URL, access key, secret key" in result["reason"]


def test_s3_endpoint_normalization():
    helper = load()
    assert helper.gitlab_s3_endpoint("https://S3.example.test:443/") == "https://s3.example.test"
    assert helper.gitlab_s3_endpoint("http://s3.example.test:9000") == "http://s3.example.test:9000"
    assert helper.gitlab_s3_endpoint("s3.example.test", 9000, True) == "https://s3.example.test:9000"
    assert helper.gitlab_s3_endpoint("ftp://s3.example.test") == ""
    assert helper.gitlab_s3_endpoint("https://s3.example.test/bucket") == ""


def test_new_install_renders_connection_documents():
    helper = load()
    result = helper.gitlab_resolve_object_storage({
        **S3, "region": "eu-west-1", "path_style": False, "tls_verify": False,
        "buckets": {"registry": "corp-registry"},
    })
    assert result["action"] == "configure"
    assert result["create_buckets"] is False
    docs = helper.gitlab_object_storage_secrets(result)
    rails = yaml.safe_load(docs["connection"])
    assert rails["endpoint"] == "https://s3.example.test"
    assert rails["region"] == "eu-west-1"
    assert rails["path_style"] is False
    registry = yaml.safe_load(docs["registry"])["s3"]
    assert registry["bucket"] == "corp-registry"
    assert registry["regionendpoint"] == "https://s3.example.test"
    assert "host_bucket = %(bucket)s.s3.example.test" in docs["backup"]
    assert "check_ssl_certificate = False" in docs["backup"]
    assert helper.gitlab_resolve_object_storage({**S3, "buckets": {"lfs": "Bad_Name"}})["ok"] is False


def test_installed_connection_is_preserved():
    helper = load()
    result = helper.gitlab_resolve_object_storage(installed())
    assert result["action"] == "preserve"
    assert result["endpoint"] == "http://gitlab-object-storage:9000"
    assert result["access_key"] == "old"
    same = helper.gitlab_resolve_object_storage(installed(endpoint="http://gitlab-object-storage:9000"))
    assert same["action"] == "preserve"


def test_keep_existing_requires_an_installed_gitlab():
    helper = load()
    kept = helper.gitlab_resolve_object_storage(installed(keep_existing=True, **S3))
    assert kept["action"] == "preserve"
    assert kept["endpoint"] == "http://gitlab-object-storage:9000"
    absent = helper.gitlab_resolve_object_storage({**S3, "keep_existing": True})
    assert absent["ok"] is False
    assert "no installed GitLab" in absent["reason"]


def test_installed_connection_rejects_migration():
    helper = load()
    moved = helper.gitlab_resolve_object_storage(installed(**S3))
    assert "requires a migration" in moved["reason"]
    assert moved["secret_key"] == ""
    renamed = helper.gitlab_resolve_object_storage(installed(buckets={"lfs": "other-lfs"}))
    assert "requires a migration" in renamed["reason"]
    lost = helper.gitlab_resolve_object_storage(installed(connection_secret={}, **S3))
    assert lost["ok"] is False


def test_custom_secret_reference_is_kept():
    helper = load()
    cr = helper.gitlab_build_cr({
        "hostname": "gitlab.example.test", "chart_version": "10.6.5",
        "object_storage_refs": {"connection": {"secret": "corp-s3", "key": "conn"}},
    })
    assert helper.gitlab_existing_object_storage(cr)["refs"]["connection"] == {
        "secret": "corp-s3", "key": "conn",
    }


def test_migration_conflict_rejects_storage_class_change():
    helper = load()
    conflict = helper.gitlab_existing_migration_conflict(
        {"storage_class": "ocs-storagecluster-ceph-rbd"},
        {"storage_class": "nfs-storage"},
    )
    assert "requires a migration" in conflict


def test_public_image_is_disconnected_limitation():
    helper = load()
    report = helper.gitlab_image_report(
        {"redis": "docker.io/library/redis:7.2"},
        True,
    )
    assert report["ok"] is False
    assert report["limitations"]


def lookups(helper, params, **override):
    docs = helper.gitlab_object_storage_secrets({**S3, "tls_verify": False})
    out = []
    for item in helper.gitlab_existing_object_storage(params["existing_cr"])["secrets"]:
        status = override.get(item["document"], 200)
        body = secret(**{item["key"]: docs[item["document"]]}) if status == 200 else {}
        out.append({"item": item, "status": status, "json": body})
    return out


def test_installed_secrets_are_validated():
    helper = load()
    params = installed()
    resolve = lambda extra=None, **o: helper.gitlab_resolve_object_storage(
        {**params, **(extra or {}), "lookups": lookups(helper, params, **o)})
    kept = resolve()
    assert kept["action"] == "preserve" and kept["write"] == [] and kept["check_buckets"]
    assert kept["tls_verify"] is False
    assert resolve(registry=404)["write"] == ["registry"]
    assert "HTTP 403" in resolve(S3, connection=403)["reason"]
    assert resolve(connection=404)["ok"] is False
    restored = resolve(S3, connection=404)
    assert restored["write"] == ["connection"] and "registry" in restored["refs"]
    assert resolve({**S3, "buckets": {"lfs": "other-lfs"}}, connection=404)["ok"] is False


def test_node_problems_only_for_affected_pods():
    helper = load()
    nodes = [{"metadata": {"name": "a"}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}},
             {"metadata": {"name": "b"}, "status": {"conditions": [{"type": "Ready", "status": "False"}]}}]
    pod = lambda n: {"metadata": {"name": "p"}, "spec": {"nodeName": n}, "status": {"phase": "Running"}}
    assert helper.gitlab_node_problems([pod("a")], nodes) == ""
    assert "oc describe node" in helper.gitlab_node_problems([pod("b")], nodes)
