"""Preflight GitLab object storage and TLS choices must reach generated vars."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
OVERLAY = ROOT / "roles/bootstrap_generate_env_vars/files/overlay_preflight_component_values.py"


def run_overlay(tmp_path: Path, gitlab: dict, connectivity: str = "connected"):
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    preflight = {
        "environment": "t",
        "connectivity": connectivity,
        "components": ["openshift"],
        "component_apps": {"openshift": ["gitlab"]},
        "component_options": {"gitlab": ["install"]},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {"gitlab": gitlab},
    }
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(OVERLAY)],
        env={
            **os.environ,
            "ADO_PREFLIGHT_JSON": str(preflight_path),
            "ADO_ENV_DIR": str(env_dir),
            "ADO_SELECTED_COMPONENTS": json.dumps(["gitlab"]),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    data = yaml.safe_load((env_dir / "vars_gitlab.yml").read_text(encoding="utf-8"))
    vault_path = env_dir / "vault_gitlab.yml"
    vault_text = vault_path.read_text(encoding="utf-8") if vault_path.exists() else ""
    return data, vault_text


def test_retired_dedicated_mode_is_dropped(tmp_path: Path) -> None:
    data, vault_text = run_overlay(tmp_path, {
        "hostname": "gitlab.apps.example.test",
        "root_password": "unit-test-password",
        "object_storage_mode": "dedicated",
        "object_storage_image": "example.test/minio:1",
        "object_storage_storage_size": "20Gi",
        "tls_mode": "edge",
        "recover_stuck_pods": True,
        "postgres_reset_data": True,
        "gitlab_install_postgres_reset_data": True,
        "storage_size": "50Gi",
    })
    text = json.dumps(data)
    for retired in ("object_storage_mode", "object_storage_image", "object_storage_storage_size"):
        assert retired not in text
    assert data["gitlab_install_object_storage_endpoint"] == ""
    assert data["gitlab_install_object_storage_keep_existing"] is True
    assert data["gitlab_install_object_storage_create_buckets"] is False
    assert data["gitlab_install_tls_mode"] == "edge"
    assert data["gitlab_install_storage_size"] == "50Gi"
    assert "recover_stuck_pods" not in text
    assert "postgres_reset_data" not in text
    assert "unit-test-password" in vault_text


def test_external_s3_secrets_go_to_vault(tmp_path: Path) -> None:
    data, vault_text = run_overlay(tmp_path, {
        "hostname": "gitlab.apps.example.test",
        "root_password": "unit-test-password",
        "object_storage_mode": "external",
        "object_storage_endpoint": "s3.example.test",
        "object_storage_access_key": "AKIAEXAMPLE",
        "object_storage_secret_key": "s3-secret",
        "object_storage_create_buckets": True,
        "tls_mode": "cert_manager",
        "tls_issuer_name": "apps-issuer",
        "tls_issuer_kind": "ClusterIssuer",
    })
    assert "gitlab_install_object_storage_mode" not in data
    assert data["gitlab_install_object_storage_endpoint"] == "http://s3.example.test:9000"
    assert data["gitlab_install_object_storage_create_buckets"] is True
    assert data["gitlab_install_tls_issuer_name"] == "apps-issuer"
    assert "s3-secret" in vault_text
    assert "AKIAEXAMPLE" in vault_text
    assert "s3-secret" not in json.dumps(data)


def test_s3_connection_settings_are_generated(tmp_path: Path) -> None:
    data, _vault = run_overlay(tmp_path, {
        "hostname": "gitlab.apps.example.test",
        "root_password": "unit-test-password",
        "object_storage_endpoint": "https://s3.example.test",
        "object_storage_region": "eu-west-1",
        "object_storage_tls_verify": False,
        "object_storage_replacement": "review",
        "object_storage_ca_cert": "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n",
        "object_storage_path_style": False,
        "object_storage_buckets": {"lfs": "corp-lfs", "tmp": ""},
    })
    assert data["gitlab_install_object_storage_endpoint"] == "https://s3.example.test"
    assert data["gitlab_install_object_storage_region"] == "eu-west-1"
    assert data["gitlab_install_object_storage_tls_verify"] is False
    assert data["gitlab_install_object_storage_replacement"] == "review"
    assert data["gitlab_install_object_storage_ca_cert"] == "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----"
    assert data["gitlab_install_object_storage_path_style"] is False
    assert data["gitlab_install_object_storage_buckets"] == {"lfs": "corp-lfs"}


def test_disconnected_flag_is_generated(tmp_path: Path) -> None:
    data, _vault = run_overlay(tmp_path, {
        "hostname": "gitlab.apps.example.test",
        "root_password": "unit-test-password",
        "object_storage_mode": "dedicated",
    }, connectivity="disconnected")
    assert data["gitlab_install_disconnected"] is True


def test_empty_gitlab_hostname_derives_gitlab_apps_domain(tmp_path: Path) -> None:
    data, _vault = run_overlay(tmp_path, {
        "hostname": "",
        "root_password": "unit-test-password",
        "object_storage_mode": "dedicated",
    })
    assert data["gitlab_install_hostname"] == "gitlab.apps.example.test"
    assert data["hostname"] == "gitlab.apps.example.test"


def test_deployment_mode_disconnected_is_generated(tmp_path: Path) -> None:
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    preflight = {
        "environment": "t",
        "deployment_mode": "disconnected",
        "components": ["openshift"],
        "component_apps": {"openshift": ["gitlab"]},
        "component_options": {"gitlab": ["install"]},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {
            "gitlab": {
                "hostname": "gitlab.apps.example.test",
                "root_password": "unit-test-password",
                "object_storage_mode": "dedicated",
            }
        },
    }
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(OVERLAY)],
        env={
            **os.environ,
            "ADO_PREFLIGHT_JSON": str(preflight_path),
            "ADO_ENV_DIR": str(env_dir),
            "ADO_SELECTED_COMPONENTS": json.dumps(["gitlab"]),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    data = yaml.safe_load((env_dir / "vars_gitlab.yml").read_text(encoding="utf-8"))
    assert data["gitlab_install_disconnected"] is True


def test_nfs_override_is_generated(tmp_path: Path) -> None:
    for index, (extra, expected) in enumerate([({}, False), ({"allow_unsupported_nfs": False}, False),
                                               ({"allow_unsupported_nfs": True}, True)]):
        work = tmp_path / str(index)
        work.mkdir()
        data, _vault = run_overlay(work, {"root_password": "unit-test-password", "storage": "shared", **extra})
        assert data["gitlab_install_allow_unsupported_nfs"] is expected
        assert data["components_env"]["gitlab"]["gitlab_install_allow_unsupported_nfs"] is expected
