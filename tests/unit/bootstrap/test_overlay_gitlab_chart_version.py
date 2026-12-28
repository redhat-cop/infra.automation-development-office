"""Preflight GitLab chart version must reach generated vars, not Vault."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
OVERLAY = ROOT / "roles/bootstrap_generate_env_vars/files/overlay_preflight_component_values.py"


def run_overlay(tmp_path: Path, chart_version):
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    gitlab = {
        "hostname": "gitlab.apps.example.test",
        "root_password": "unit-test-password",
    }
    if chart_version is not None:
        gitlab["chart_version"] = chart_version
    preflight = {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": ["gitlab"]},
        "component_options": {"gitlab": ["install"]},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {"gitlab": gitlab},
    }
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(copy.deepcopy(preflight)), encoding="utf-8")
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
    assert result.returncode == 0, result.stderr
    data = yaml.safe_load((env_dir / "vars_gitlab.yml").read_text(encoding="utf-8"))
    vault_path = env_dir / "vault_gitlab.yml"
    vault_text = vault_path.read_text(encoding="utf-8") if vault_path.exists() else ""
    return data, vault_text


def test_missing_chart_version_generates_auto(tmp_path: Path) -> None:
    data, vault_text = run_overlay(tmp_path, None)
    assert data["chart_version"] == "auto"
    assert data["gitlab_install_chart_version"] == "auto"
    assert data["components_env"]["gitlab"]["chart_version"] == "auto"
    assert "chart_version" not in vault_text
    assert "vault_gitlab_root_password" in vault_text


def test_explicit_chart_version_is_preserved(tmp_path: Path) -> None:
    data, vault_text = run_overlay(tmp_path, "10.6.5")
    assert data["chart_version"] == "10.6.5"
    assert data["gitlab_install_chart_version"] == "10.6.5"
    assert "10.6.5" not in vault_text
