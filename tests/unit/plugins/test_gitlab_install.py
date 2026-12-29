"""GitLab install helpers build a CRD-valid chart-values resource."""

from __future__ import annotations

import importlib.util
from pathlib import Path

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


def test_existing_object_storage_mode_is_preserved():
    helper = load()
    dedicated = helper.gitlab_infer_object_storage_mode("", True, True)
    external = helper.gitlab_infer_object_storage_mode("", True, False)
    fresh = helper.gitlab_infer_object_storage_mode("", False, False)
    assert dedicated["mode"] == "dedicated"
    assert external["mode"] == "external"
    assert fresh["ok"] is False


def test_migration_conflict_rejects_storage_class_change():
    helper = load()
    conflict = helper.gitlab_existing_migration_conflict(
        {"storage_class": "ocs-storagecluster-ceph-rbd"},
        {"storage_class": "nfs-storage"},
    )
    assert "requires a migration" in conflict


def test_public_minio_image_is_disconnected_limitation():
    helper = load()
    report = helper.gitlab_image_report(
        {"object_storage": "quay.io/minio/minio:RELEASE.2024-12-18T13-15-44Z"},
        True,
    )
    assert report["ok"] is False
    assert report["limitations"]
