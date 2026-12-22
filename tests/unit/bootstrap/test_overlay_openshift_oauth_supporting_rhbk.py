"""Focused OpenShift OAuth must consume saved in-cluster RHBK TLS/CA without deploying RHBK."""

from __future__ import annotations

import base64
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
GENERATE = ROOT / "roles/bootstrap_generate_env_vars/tasks/main.yml"
OAUTH_PLAYBOOK = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/openshift"
    / "ado-configure-oauth-with-rhbk-bootstrap.yml"
)

PASSWORD = "rhbk-admin-pass-9f2"
CA_PEM = (
    "-----BEGIN CERTIFICATE-----\n"
    "MIIBsupportingRHBKoauthCA==\n"
    "-----END CERTIFICATE-----\n"
)
CA_B64 = base64.b64encode(CA_PEM.encode("utf-8")).decode("ascii")


def rhbk_form(**extra):
    data = {
        "hostname": "keycloak.apps.example.test",
        "realm": "demo",
        "admin_user": "admin",
        "admin_password": PASSWORD,
        "tls_mode": "cert_manager",
        "cert_manager": True,
        "ocp_rhbk_issuer_kind": "ClusterIssuer",
        "ocp_rhbk_issuer_name": "idm-acme",
        "namespace": "keycloak",
        "skip_tls_verify": False,
        "clients": [
            {
                "id": "OpenshiftDev",
                "name": "OpenShift",
                "source": "openshift",
                "redirect_uris": "https://oauth.apps.example.test/*",
                "web_origins": "https://oauth.apps.example.test",
            }
        ],
    }
    data.update(extra)
    return data


def focused_oauth_preflight(*, rhbk=None, oauth=None, cert_manager=None, apps=None, options=None):
    component_config = {}
    if rhbk is not None:
        component_config["rhbk"] = rhbk
    if cert_manager is not None:
        component_config["cert_manager"] = cert_manager
    oauth_cfg = {
        "idp_name": "Keycloak",
        "keycloak_hostname": "keycloak.apps.example.test",
        "realm": "demo",
        "client_id": "OpenshiftDev",
        "admin_user": "admin",
        "admin_password": PASSWORD,
        "verify_ssl": True,
    }
    if oauth:
        oauth_cfg.update(oauth)
    return {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": list(apps or [])},
        "component_options": {
            "openshift": ["oauth_rhbk"],
            **(options or {}),
        },
        "openshift": {"apps_domain": "apps.example.test", "oauth_rhbk": oauth_cfg},
        "component_config": component_config,
    }


def run(tmp_path, preflight, selected):
    env_dir = tmp_path / "env"
    env_dir.mkdir(exist_ok=True)
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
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


def test_oauth_playbook_loads_vars_rhbk_not_cert_manager():
    text = OAUTH_PLAYBOOK.read_text(encoding="utf-8")
    assert "vars_{{ component }}.yml" in text
    assert "vars_cert_manager.yml" not in text
    assert "component: rhbk" in text


def test_components_list_does_not_select_rhbk_from_config_alone():
    text = GENERATE.read_text(encoding="utf-8")
    assert "bootstrap_generate_env_vars_preflight.component_apps.openshift" in text
    rhbk_selected = text[text.find("bootstrap_generate_env_vars_preflight_rhbk_selected:"):]
    rhbk_selected = rhbk_selected[: rhbk_selected.find("when:")]
    assert "component_config" not in rhbk_selected
    assert "'rhbk' in bootstrap_generate_env_vars_preflight_components" in rhbk_selected


def test_saved_incluster_rhbk_excluded_from_run_keeps_tls_and_is_not_external(tmp_path):
    result, env_dir = run(
        tmp_path,
        focused_oauth_preflight(rhbk=rhbk_form()),
        ["openshift"],
    )
    assert result.returncode == 0, result.stderr
    data = load(env_dir, "vars_rhbk.yml")
    assert data["ocp_oidc_auth_keycloak_external"] is False
    assert data["tls_mode"] == "cert_manager"
    assert data["ocp_rhbk_issuer_name"] == "idm-acme"
    assert data["ocp_rhbk_issuer_kind"] == "ClusterIssuer"
    assert data["ocp_oidc_auth_keycloak_namespace"] == "keycloak"
    assert data["ocp_rhbk_tls_secret_name"] == "keycloak-tls-secret"
    assert data["ocp_rhbk_verify_ssl"] is True
    assert data["rhbk_skip_tls_verify"] is False
    assert data["ocp_oidc_auth_owns_connection"] is True
    assert data["ocp_oidc_auth_rhbk_realm"] == "demo"
    assert data["rhbk_realm"] == "demo"
    assert "rhbk_clients" not in data
    assert "install_rhbk_platform" not in data
    assert load(env_dir, "vars_cert_manager.yml") is None


def test_idm_ca_from_saved_cert_manager_lands_on_vars_rhbk(tmp_path):
    result, env_dir = run(
        tmp_path,
        focused_oauth_preflight(
            rhbk=rhbk_form(),
            cert_manager={"idm_ca_bundle_content_base64": CA_B64, "update_default_ingress": False},
        ),
        ["openshift"],
    )
    assert result.returncode == 0, result.stderr
    data = load(env_dir, "vars_rhbk.yml")
    assert "BEGIN CERTIFICATE" in data["idm_ca_bundle_pem"]
    assert "BEGIN CERTIFICATE" in data["idm"]["ca_bundle_pem"]
    assert data["ocp_oidc_auth_keycloak_external"] is False
    assert load(env_dir, "vars_cert_manager.yml") is None


def test_explicit_ca_pem_is_written_for_supporting_incluster_rhbk(tmp_path):
    result, env_dir = run(
        tmp_path,
        focused_oauth_preflight(
            rhbk=rhbk_form(),
            oauth={"ocp_oidc_auth_ca_pem": CA_PEM},
        ),
        ["openshift"],
    )
    assert result.returncode == 0, result.stderr
    data = load(env_dir, "vars_rhbk.yml")
    assert data["ocp_oidc_auth_ca_pem"].strip() == CA_PEM.strip()
    assert "BEGIN CERTIFICATE" in data["idm_ca_bundle_pem"]


def test_clusterissuer_fields_present_when_ca_pem_missing(tmp_path):
    result, env_dir = run(
        tmp_path,
        focused_oauth_preflight(rhbk=rhbk_form()),
        ["openshift"],
    )
    assert result.returncode == 0, result.stderr
    data = load(env_dir, "vars_rhbk.yml")
    assert data.get("idm_ca_bundle_pem") in (None, "")
    assert data["ocp_rhbk_issuer_name"] == "idm-acme"
    assert data["ocp_rhbk_verify_ssl"] is True


def test_default_ingress_flag_copied_for_incluster_ingress_signed_rhbk(tmp_path):
    result, env_dir = run(
        tmp_path,
        focused_oauth_preflight(
            rhbk=rhbk_form(
                tls_mode="ingress_copy",
                cert_manager=False,
                ocp_rhbk_use_default_ingress_cert=True,
            )
        ),
        ["openshift"],
    )
    assert result.returncode == 0, result.stderr
    data = load(env_dir, "vars_rhbk.yml")
    assert data["ocp_oidc_auth_keycloak_external"] is False
    assert data["ocp_rhbk_use_default_ingress_cert"] is True
    assert data["tls_mode"] == "ingress_copy"


def test_missing_ca_with_verify_enabled_does_not_invent_trust(tmp_path):
    result, env_dir = run(
        tmp_path,
        focused_oauth_preflight(rhbk=rhbk_form(), oauth={"verify_ssl": True}),
        ["openshift"],
    )
    assert result.returncode == 0, result.stderr
    data = load(env_dir, "vars_rhbk.yml")
    assert data["ocp_rhbk_verify_ssl"] is True
    assert not data.get("idm_ca_bundle_pem")
    assert not data.get("ocp_oidc_auth_ca_pem")


def test_explicit_skip_tls_enabled_and_disabled(tmp_path):
    skip_root = tmp_path / "skip"
    skip_root.mkdir()
    skipped, env_skip = run(
        skip_root,
        focused_oauth_preflight(rhbk=rhbk_form(), oauth={"verify_ssl": False}),
        ["openshift"],
    )
    assert skipped.returncode == 0, skipped.stderr
    skipped_vars = load(env_skip, "vars_rhbk.yml")
    assert skipped_vars["ocp_rhbk_verify_ssl"] is False
    assert skipped_vars["rhbk_realm"] == "demo"
    assert skipped_vars["ocp_oidc_auth_owns_connection"] is True

    verify_root = tmp_path / "verify"
    verify_root.mkdir()
    verified, env_verify = run(
        verify_root,
        focused_oauth_preflight(rhbk=rhbk_form(skip_tls_verify=False), oauth={"verify_ssl": True}),
        ["openshift"],
    )
    assert verified.returncode == 0, verified.stderr
    data = load(env_verify, "vars_rhbk.yml")
    assert data["ocp_rhbk_verify_ssl"] is True
    assert data["rhbk_skip_tls_verify"] is False


def test_explicit_external_keycloak_does_not_inherit_cluster_ca(tmp_path):
    leftover = rhbk_form(hostname="keycloak.stale.example.test", realm="stale")
    result, env_dir = run(
        tmp_path,
        focused_oauth_preflight(
            rhbk=leftover,
            oauth={
                "idp_name": "Corp-SSO",
                "keycloak_hostname": "sso.corp.example.test",
                "realm": "corp",
                "client_id": "corp-openshift",
                "admin_user": "kcadmin",
                "admin_password": "external-kc-pass-7c1",
            },
            cert_manager={"idm_ca_bundle_content_base64": CA_B64},
        ),
        ["openshift"],
    )
    assert result.returncode == 0, result.stderr
    data = load(env_dir, "vars_rhbk.yml")
    assert data["ocp_oidc_auth_rhbk_hostname"] == "sso.corp.example.test"
    assert data["ocp_oidc_auth_keycloak_external"] is True
    assert "stale" not in json.dumps(data)
    assert not data.get("idm_ca_bundle_pem")
    assert "BEGIN CERTIFICATE" not in json.dumps(data.get("idm") or {})


def test_rhbk_selected_run_still_inherits_and_is_not_external(tmp_path):
    preflight = focused_oauth_preflight(
        rhbk=rhbk_form(),
        apps=["rhbk"],
        options={"rhbk": ["client"]},
        oauth={"client_id": "OpenshiftDev", "keycloak_hostname": "", "realm": "", "admin_user": "", "admin_password": ""},
    )
    result, env_dir = run(tmp_path, preflight, ["openshift", "rhbk"])
    assert result.returncode == 0, result.stderr
    data = load(env_dir, "vars_rhbk.yml")
    assert data["ocp_oidc_auth_keycloak_external"] is False
    assert data["openshift_oidc_auth"]["issuer"] == "https://keycloak.apps.example.test/realms/demo"
    assert data["tls_mode"] == "cert_manager"
    assert data["ocp_rhbk_issuer_name"] == "idm-acme"
    assert "ocp_oidc_auth_owns_connection" not in data
    assert data["rhbk_realm"] == "demo"


def test_focused_oauth_realm_rhdev_is_not_left_for_registry_default(tmp_path):
    result, env_dir = run(
        tmp_path,
        focused_oauth_preflight(
            rhbk=rhbk_form(realm="rhdev"),
            oauth={"realm": "rhdev"},
        ),
        ["openshift"],
    )
    assert result.returncode == 0, result.stderr
    data = load(env_dir, "vars_rhbk.yml")
    assert data["ocp_oidc_auth_owns_connection"] is True
    assert data["ocp_oidc_auth_rhbk_realm"] == "rhdev"
    assert data["rhbk_realm"] == "rhdev"
    assert data["ocp_rhbk_realm"] == "rhdev"
    assert data["rhbk_realm"] != "rhlab"


def test_replaced_openshift_token_is_written_to_generated_vault(tmp_path):
    first = focused_oauth_preflight(rhbk=rhbk_form())
    first["openshift"]["token"] = "sha256~first-token-aaa"
    first["openshift"]["api_host"] = "https://api.example.test:6443"
    result, env_dir = run(tmp_path, first, ["openshift"])
    assert result.returncode == 0, result.stderr
    vault = load(env_dir, "vault_openshift.yml")
    assert vault["token"] == "sha256~first-token-aaa"

    second = focused_oauth_preflight(rhbk=rhbk_form())
    second["openshift"]["token"] = "sha256~second-token-bbb"
    second["openshift"]["api_host"] = "https://api.example.test:6443"
    rerun, env_dir = run(tmp_path, second, ["openshift"])
    assert rerun.returncode == 0, rerun.stderr
    vault = load(env_dir, "vault_openshift.yml")
    assert vault["token"] == "sha256~second-token-bbb"
    assert vault["token"] != "sha256~first-token-aaa"
