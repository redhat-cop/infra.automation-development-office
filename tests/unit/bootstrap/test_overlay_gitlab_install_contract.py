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


def test_dedicated_object_storage_and_edge_tls(tmp_path: Path) -> None:
    data, vault_text = run_overlay(tmp_path, {
        "hostname": "gitlab.apps.example.test",
        "root_password": "unit-test-password",
        "object_storage_mode": "dedicated",
        "tls_mode": "edge",
        "storage_size": "50Gi",
    })
    assert data["gitlab_install_object_storage_mode"] == "dedicated"
    assert data["gitlab_install_tls_mode"] == "edge"
    assert data["gitlab_install_storage_size"] == "50Gi"
    assert data["gitlab_install_recover_stuck_pods"] is False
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
    assert data["gitlab_install_object_storage_mode"] == "external"
    assert data["gitlab_install_object_storage_endpoint"] == "s3.example.test"
    assert data["gitlab_install_tls_issuer_name"] == "apps-issuer"
    assert "s3-secret" in vault_text
    assert "AKIAEXAMPLE" in vault_text
    assert "s3-secret" not in json.dumps(data)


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
