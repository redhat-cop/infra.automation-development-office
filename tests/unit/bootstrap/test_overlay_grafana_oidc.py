"""Grafana OIDC reuses saved RHBK configuration without selecting RHBK."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
FILES = Path(
    os.environ.get("ADO_OIDC_FILES_UNDER_TEST") or ROOT / "roles/bootstrap_generate_env_vars/files"
)
OVERLAY = FILES / "overlay_preflight_component_values.py"

RHBK_PASSWORD = "rhbk-admin-pass-grafana"
GRAFANA_SECRET = "grafana-client-secret"


def with_passwords(preflight):
    out = copy.deepcopy(preflight)
    grafana = out.setdefault("component_config", {}).setdefault("grafana", {})
    grafana.setdefault("admin_password", "unit-test-password")
    return out


def run(tmp_path, preflight, selected):
    env_dir = tmp_path / "env"
    env_dir.mkdir(exist_ok=True)
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(with_passwords(preflight)), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(OVERLAY)],
        env={
            **os.environ,
            "ADO_PREFLIGHT_JSON": str(preflight_path),
            "ADO_ENV_DIR": str(env_dir),
            "ADO_SELECTED_COMPONENTS": json.dumps(selected),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return result, env_dir


def load(env_dir, name):
    path = env_dir / name
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None


def grafana_only_preflight(*, aap_enabled=True, skip_tls=True, mode="configured", rhbk=True):
    preflight = {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": ["grafana"]},
        "component_options": {"grafana": ["oidc"]},
        "aap": {"enabled": aap_enabled},
        "openshift": {"apps_domain": "apps.example.test", "skip_tls_verify": skip_tls},
        "component_config": {
            "grafana": {
                "hostname": "grafana.apps.example.test",
                "oidc": {
                    "enabled": True,
                    "keycloak_mode": mode,
                    "client_id": "grafana-client",
                    "client_secret": GRAFANA_SECRET,
                    "skip_tls_verify": skip_tls,
                    "verify_ssl": not skip_tls,
                },
            }
        },
    }
    if rhbk:
        preflight["component_config"]["rhbk"] = {
            "hostname": "keycloak.apps.example.test",
            "realm": "demo",
            "admin_user": "admin",
            "admin_password": RHBK_PASSWORD,
            "skip_tls_verify": skip_tls,
        }
    return preflight


def test_grafana_oidc_reuses_saved_rhbk_without_selecting_rhbk(tmp_path):
    result, env_dir = run(
        tmp_path,
        grafana_only_preflight(aap_enabled=True),
        ["grafana"],
    )
    assert result.returncode == 0, result.stderr
    grafana_vars = load(env_dir, "vars_grafana.yml")
    rhbk_vars = load(env_dir, "vars_rhbk.yml")
    vault = load(env_dir, "vault_rhbk.yml")
    assert grafana_vars["oidc"]["issuer"] == "https://keycloak.apps.example.test/realms/demo"
    assert grafana_vars["oidc"]["hostname"] == "keycloak.apps.example.test"
    assert grafana_vars["oidc"]["realm"] == "demo"
    assert grafana_vars["oidc"]["verify_ssl"] is False
    assert grafana_vars["oidc"]["skip_tls_verify"] is True
    assert "admin_password" not in grafana_vars["oidc"]
    assert grafana_vars["oidc"]["attach_groups_scope"] is False
    assert rhbk_vars["rhbk_hostname"] == "keycloak.apps.example.test"
    assert rhbk_vars["rhbk_realm"] == "demo"
    assert "rhbk_clients" not in rhbk_vars
    assert RHBK_PASSWORD in str(vault.get("rhbk_admin_password") or vault.get("vault_rhbk_admin_password"))


def test_grafana_oidc_without_aap_writes_the_same_connection(tmp_path):
    result, env_dir = run(
        tmp_path,
        grafana_only_preflight(aap_enabled=False, skip_tls=False),
        ["grafana"],
    )
    assert result.returncode == 0, result.stderr
    grafana_vars = load(env_dir, "vars_grafana.yml")
    assert grafana_vars["oidc"]["issuer"] == "https://keycloak.apps.example.test/realms/demo"
    assert grafana_vars["oidc"]["verify_ssl"] is True
    assert grafana_vars["oidc"]["attach_groups_scope"] is False


def test_grafana_oidc_manual_issuer_without_rhbk(tmp_path):
    preflight = grafana_only_preflight(mode="manual", rhbk=False, skip_tls=False)
    preflight["component_config"]["grafana"]["oidc"]["issuer"] = (
        "https://sso.corp.example.test/realms/corp"
    )
    preflight["component_config"]["grafana"]["oidc"]["issuer_manual"] = True
    result, env_dir = run(tmp_path, preflight, ["grafana"])
    assert result.returncode == 0, result.stderr
    grafana_vars = load(env_dir, "vars_grafana.yml")
    assert grafana_vars["oidc"]["issuer"] == "https://sso.corp.example.test/realms/corp"
    assert grafana_vars["oidc"]["verify_ssl"] is True
    assert grafana_vars["oidc"]["attach_groups_scope"] is False


def test_grafana_oidc_attach_groups_scope_is_written_only_when_authorized(tmp_path):
    preflight = grafana_only_preflight()
    preflight["component_config"]["grafana"]["oidc"]["attach_groups_scope"] = True
    result, env_dir = run(tmp_path, preflight, ["grafana"])
    assert result.returncode == 0, result.stderr
    grafana_vars = load(env_dir, "vars_grafana.yml")
    assert grafana_vars["oidc"]["attach_groups_scope"] is True


def test_grafana_oidc_blank_saved_realm_fails_and_does_not_invent(tmp_path):
    preflight = grafana_only_preflight()
    preflight["component_config"]["rhbk"]["realm"] = ""
    result, env_dir = run(tmp_path, preflight, ["grafana"])
    assert result.returncode != 0
    assert "Grafana OIDC: enter the Keycloak realm" in result.stderr
    assert "rhlab" not in result.stderr.lower()
    assert not (env_dir / "vars_grafana.yml").exists()


def test_grafana_oidc_legacy_aliases_and_partial_saved_config(tmp_path):
    preflight = grafana_only_preflight(aap_enabled=False)
    preflight["component_config"]["rhbk"] = {
        "rhbk_hostname": "keycloak.apps.example.test",
        "rhbk_realm": "demo",
        "admin_user": "admin",
        "admin_password": RHBK_PASSWORD,
    }
    result, env_dir = run(tmp_path, preflight, ["grafana"])
    assert result.returncode == 0, result.stderr
    grafana_vars = load(env_dir, "vars_grafana.yml")
    assert grafana_vars["oidc"]["issuer"] == "https://keycloak.apps.example.test/realms/demo"
    assert grafana_vars["oidc"]["hostname"] == "keycloak.apps.example.test"
    assert grafana_vars["oidc"]["realm"] == "demo"


def test_grafana_oidc_live_leftover_issuer_does_not_invent_realm(tmp_path):
    preflight = grafana_only_preflight(mode="", rhbk=False, skip_tls=True)
    preflight["openshift"]["apps_domain"] = "apps.ocp-dev.dev.rhlab"
    preflight["component_config"]["grafana"]["oidc"] = {
        "enabled": True,
        "client_id": "grafana",
        "client_secret": GRAFANA_SECRET,
        "issuer": "https://keycloak.apps.ocp-dev.dev.rhlab/",
        "issuer_manual": True,
        "fetch_secret_from_rhbk": True,
    }
    result, env_dir = run(tmp_path, preflight, ["grafana"])
    assert result.returncode != 0
    assert "realm" in result.stderr.lower()
    assert "Dev" not in result.stderr
    assert not (env_dir / "vars_grafana.yml").exists()


def test_grafana_oidc_live_leftover_issuer_uses_saved_rhbk_realm_when_present(tmp_path):
    preflight = grafana_only_preflight(mode="", rhbk=True, skip_tls=True, aap_enabled=False)
    preflight["openshift"]["apps_domain"] = "apps.ocp-dev.dev.rhlab"
    preflight["component_config"]["rhbk"]["hostname"] = "keycloak.apps.ocp-dev.dev.rhlab"
    preflight["component_config"]["rhbk"]["realm"] = "rhdev"
    preflight["component_config"]["grafana"]["oidc"] = {
        "enabled": True,
        "client_id": "grafana",
        "client_secret": GRAFANA_SECRET,
        "issuer": "https://keycloak.apps.ocp-dev.dev.rhlab/",
        "issuer_manual": True,
        "fetch_secret_from_rhbk": True,
    }
    result, env_dir = run(tmp_path, preflight, ["grafana"])
    assert result.returncode == 0, result.stderr
    grafana_vars = load(env_dir, "vars_grafana.yml")
    assert grafana_vars["oidc"]["issuer"] == (
        "https://keycloak.apps.ocp-dev.dev.rhlab/realms/rhdev"
    )
    assert grafana_vars["oidc"]["realm"] == "rhdev"


def test_grafana_oidc_changed_host_does_not_reuse_saved_password(tmp_path):
    preflight = grafana_only_preflight(aap_enabled=True)
    preflight["component_config"]["grafana"]["oidc"]["keycloak_url"] = (
        "https://sso.corp.example.test"
    )
    preflight["component_config"]["grafana"]["oidc"]["realm"] = "corp"
    preflight["component_config"]["grafana"]["oidc"]["admin_user"] = "kcadmin"
    preflight["component_config"]["grafana"]["oidc"]["admin_password"] = "external-admin"
    result, env_dir = run(tmp_path, preflight, ["grafana"])
    assert result.returncode == 0, result.stderr
    vault = load(env_dir, "vault_rhbk.yml") or {}
    vault_blob = str(vault)
    assert "external-admin" in vault_blob
    assert RHBK_PASSWORD not in vault_blob
