# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for FreeIPA-aware RHBK LDAP federation config builder."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
HELPER = ROOT / "roles/bootstrap_generate_env_vars/files/rhbk_ldap_federation.py"
SCRIPT = Path(
    os.environ.get("ADO_OVERLAY_SCRIPT_UNDER_TEST")
    or ROOT / "roles/bootstrap_generate_env_vars/files/overlay_preflight_component_values.py"
)


def _load_helper():
    spec = importlib.util.spec_from_file_location("rhbk_ldap_federation", HELPER)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_freeipa_defaults_use_ipauniqueid_not_nsuniqueid():
    mod = _load_helper()
    cfg = mod.build_rhbk_ldap_config(
        public={
            "federation_provider": "freeipa",
            "federation_ldap_url": "ldap://idm.example.test",
            "federation_bind_dn": "uid=bind,cn=users,cn=accounts,dc=example,dc=test",
            "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=test",
        },
        secret={"federation_bind_password": "secret"},
    )
    assert cfg["uuidLDAPAttribute"] == "ipaUniqueID"
    assert cfg["searchScope"] == "2"
    assert "posixAccount" in cfg["userObjectClasses"]
    assert cfg["vendor"] == "rhds"
    assert cfg["connectionUrl"] == "ldap://idm.example.test"
    assert cfg["bindDn"].startswith("uid=bind")


def test_cn_accounts_users_dn_selects_freeipa_even_when_vendor_rhds():
    mod = _load_helper()
    cfg = mod.build_rhbk_ldap_config(
        public={
            "federation_provider": "ldap",
            "federation_vendor": "rhds",
            "federation_ldap_url": "ldaps://idm.example.test",
            "federation_bind_dn": "cn=Directory Manager",
            "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=com",
        },
        secret={"federation_bind_password": "x"},
        existing={
            "uuidLDAPAttribute": "nsuniqueid",
            "searchScope": "1",
            "userObjectClasses": "inetOrgPerson",
        },
    )
    assert cfg["uuidLDAPAttribute"] == "ipaUniqueID"
    assert cfg["searchScope"] == "2"
    assert "posixAccount" in cfg["userObjectClasses"]
    assert cfg["vendor"] == "rhds"


def test_empty_form_strings_do_not_wipe_existing_ldap_config():
    mod = _load_helper()
    existing = {
        "connectionUrl": "ldap://idm.example.test",
        "bindDn": "cn=Directory Manager",
        "usersDn": "cn=users,cn=accounts,dc=example,dc=test",
        "bindCredential": "keep-me",
        "uuidLDAPAttribute": "ipaUniqueID",
    }
    cfg = mod.build_rhbk_ldap_config(
        public={
            "federation_provider": "freeipa",
            "federation_ldap_url": "",
            "federation_bind_dn": "",
            "federation_users_dn": "",
        },
        secret={"federation_bind_password": ""},
        existing=existing,
    )
    assert cfg["connectionUrl"] == "ldap://idm.example.test"
    assert cfg["bindDn"] == "cn=Directory Manager"
    assert cfg["bindCredential"] == "keep-me"
    assert not mod.required_ldap_fields_missing(cfg)


def test_blank_existing_connection_url_cleared_and_filled_from_form():
    mod = _load_helper()
    cfg = mod.build_rhbk_ldap_config(
        public={
            "federation_provider": "freeipa",
            "federation_ldap_url": "ldap://idm.example.test",
            "federation_bind_dn": "cn=Directory Manager",
            "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=test",
        },
        secret={"federation_bind_password": "pw"},
        existing={
            "connectionUrl": "",
            "bindDn": "",
            "bindCredential": "old-pw",
        },
    )
    assert cfg["connectionUrl"] == "ldap://idm.example.test"
    assert cfg["bindDn"] == "cn=Directory Manager"
    assert cfg["bindCredential"] == "pw"


def test_build_ldap_group_mapper_config_uses_form_mode_and_groups_dn():
    mod = _load_helper()
    cfg = mod.build_ldap_group_mapper_config(
        public={
            "group_mapper_groups_dn": "ou=Groups,dc=example,dc=com",
            "group_mapper_sync_mode": "IMPORT",
            "group_mapper_membership_attribute": "member",
        },
        users_dn="cn=users,dc=example,dc=com",
    )
    assert cfg["groups.dn"] == "ou=Groups,dc=example,dc=com"
    assert cfg["mode"] == "IMPORT"
    assert cfg["membership.ldap.attribute"] == "member"


def test_group_mapper_defaults_from_users_dn():
    mod = _load_helper()
    groups = mod.freeipa_ldap_group_mapper_defaults(
        "cn=users,cn=accounts,dc=example,dc=test"
    )
    assert groups["groups.dn"] == "cn=groups,cn=accounts,dc=example,dc=test"
    assert groups["membership.ldap.attribute"] == "member"
    assert groups["membership.attribute.type"] == "DN"


def test_merge_ldap_config_into_vault_preserves_password_and_drops_blanks():
    mod = _load_helper()
    vault = {
        "ldap_config": {
            "connectionUrl": "",
            "bindDn": "cn=Directory Manager",
            "bindCredential": "vault-pw",
        }
    }
    changed = mod.merge_ldap_config_into_vault(
        vault,
        {
            "connectionUrl": "ldap://idm.example.test",
            "usersDn": "cn=users,cn=accounts,dc=example,dc=test",
            "bindCredential": "",
            "uuidLDAPAttribute": "ipaUniqueID",
        },
    )
    assert changed is True
    assert vault["ldap_config"]["connectionUrl"] == "ldap://idm.example.test"
    assert vault["ldap_config"]["bindCredential"] == "vault-pw"
    assert "" not in vault["ldap_config"].values()


def _run_overlay(
    tmp_path: Path,
    rhbk_cfg: dict,
    options: list[str] | None = None,
    extra_preflight: dict | None = None,
) -> dict:
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    # Seed a vault with blank URL to reproduce the wipe failure mode.
    (env_dir / "vault_rhbk.yml").write_text(
        yaml.safe_dump(
            {
                "ldap_config": {
                    "connectionUrl": "",
                    "bindDn": "",
                    "bindCredential": "seed-password",
                    "usersDn": "cn=users,cn=accounts,dc=example,dc=test",
                }
            }
        ),
        encoding="utf-8",
    )
    (env_dir / "vars_rhbk.yml").write_text("{}\n", encoding="utf-8")
    preflight = {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": ["rhbk"]},
        "component_options": {"rhbk": options or ["federation"]},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {
            "rhbk": {
                "hostname": "keycloak.apps.example.test",
                "realm": "Dev",
                **rhbk_cfg,
            }
        },
    }
    if extra_preflight:
        preflight.update(extra_preflight)
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    env = {
        **os.environ,
        "ADO_PREFLIGHT_JSON": str(preflight_path),
        "ADO_ENV_DIR": str(env_dir),
        "ADO_SELECTED_COMPONENTS": '["rhbk"]',
    }
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    vault = yaml.safe_load((env_dir / "vault_rhbk.yml").read_text(encoding="utf-8"))
    vars_data = yaml.safe_load((env_dir / "vars_rhbk.yml").read_text(encoding="utf-8"))
    return {"vault": vault, "vars": vars_data}


def test_overlay_builds_ldap_config_without_empty_wipe(tmp_path: Path):
    out = _run_overlay(
        tmp_path,
        {
            "federation_name": "LDAP",
            "federation_provider": "freeipa",
            "federation_ldap_url": "ldap://idm.example.test",
            "federation_bind_dn": "cn=Directory Manager",
            "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=test",
            "federation_bind_password": "new-password",
        },
    )
    ldap = out["vault"]["ldap_config"]
    assert ldap["connectionUrl"] == "ldap://idm.example.test"
    assert ldap["bindDn"] == "cn=Directory Manager"
    assert ldap["bindCredential"] == "new-password"
    assert ldap["uuidLDAPAttribute"] == "ipaUniqueID"
    assert ldap["searchScope"] == "2"
    public = out["vars"].get("ldap_config_public") or {}
    assert public.get("connectionUrl") == "ldap://idm.example.test"
    assert "bindCredential" not in public
    groups = out["vars"].get("ldap_group_config") or {}
    assert groups.get("groups.dn") == "cn=groups,cn=accounts,dc=example,dc=test"


def test_overlay_empty_form_keeps_seed_password_and_fills_url(tmp_path: Path):
    # Form left password blank; URL provided - must keep seed password, fill URL.
    out = _run_overlay(
        tmp_path,
        {
            "federation_name": "LDAP",
            "federation_provider": "freeipa",
            "federation_ldap_url": "ldap://idm.example.test",
            "federation_bind_dn": "cn=Directory Manager",
            "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=test",
            "federation_bind_password": "",
        },
    )
    ldap = out["vault"]["ldap_config"]
    assert ldap["connectionUrl"] == "ldap://idm.example.test"
    assert ldap["bindCredential"] == "seed-password"


def test_overlay_group_mapper_without_federation_uses_form_fields(tmp_path: Path):
    out = _run_overlay(
        tmp_path,
        {
            "federation_name": "IDM",
            "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=test",
            "group_mapper_groups_dn": "ou=Groups,dc=example,dc=test",
            "group_mapper_sync_mode": "IMPORT",
            "group_mapper_membership_attribute": "member",
            "group_mapper_membership_attribute_type": "DN",
            "group_mapper_preserve_inheritance": "true",
            "group_mapper_ignore_missing_groups": "false",
        },
        options=["group_mapper"],
    )
    groups = out["vars"].get("ldap_group_config") or {}
    assert out["vars"].get("rhbk_federation_name") == "IDM"
    assert groups.get("groups.dn") == "ou=Groups,dc=example,dc=test"
    assert groups.get("mode") == "IMPORT"
    assert groups.get("preserve.group.inheritance") == "true"
    assert "ldap_config" not in out["vars"] or not out["vars"].get("ldap_config_public")


def test_overlay_client_scopes_and_token_mappers_and_idp(tmp_path: Path):
    out = _run_overlay(
        tmp_path,
        {
            "client_scope_name": "groups",
            "client_scope_protocol": "openid-connect",
            "client_scope_mapper_name": "groups",
            "client_scope_mapper_claim": "groups",
            "client_scope_mapper_claim_type": "String",
            "idp_alias": "entra",
            "idp_client_id": "app-id",
            "idp_client_secret": "idp-secret",
            "idp_discovery_url": "https://login.example.test/tenant/v2.0/.well-known/openid-configuration",
            "application_token_mappers": [
                {
                    "client_id": "grafana-client",
                    "name": "groups",
                    "mapper_type": "oidc-group-membership-mapper",
                    "claim": "groups",
                    "claim_type": "String",
                    "full_path": False,
                }
            ],
        },
        options=["client_scopes", "idp", "client_mappers"],
    )
    vars_data = out["vars"]
    vault = out["vault"]
    assert vars_data.get("rhbk_client_scope_name") == "groups"
    assert vars_data.get("rhbk_client_scope_protocol") == "openid-connect"
    assert vars_data.get("rhbk_client_mapper_claim") == "groups"
    assert vars_data.get("rhbk_client_mapper_claim_type") == "String"
    assert vars_data.get("entra_idp_alias") == "entra"
    assert vars_data.get("entra_client_id") == "app-id"
    assert vars_data.get("rhbk_setup_idp_entra_discovery_url") == "https://login.example.test/tenant/v2.0"
    assert vault.get("entra_client_secret") == "idp-secret"
    mappers = vars_data.get("rhbk_application_token_mappers") or []
    assert len(mappers) == 1
    assert mappers[0]["client_id"] == "grafana-client"
    assert mappers[0]["mapper_type"] == "oidc-group-membership-mapper"


def test_plain_ldap_does_not_enable_starttls_or_skip_truststore():
    mod = _load_helper()
    cfg = mod.build_rhbk_ldap_config(
        public={
            "federation_provider": "ldap",
            "federation_ldap_url": "ldap://idm.example.test",
            "federation_bind_dn": "cn=Directory Manager",
            "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=test",
            "federation_skip_tls_verify": True,
            "federation_start_tls": False,
        },
        secret={"federation_bind_password": "secret"},
    )
    assert cfg["startTls"] == "false"
    assert cfg["useTruststoreSpi"] == "ldapsOnly"


def test_ldaps_and_starttls_honor_skip_tls():
    mod = _load_helper()
    verified = mod.build_rhbk_ldap_config(
        public={
            "federation_ldap_url": "ldaps://idm.example.test",
            "federation_bind_dn": "cn=Directory Manager",
            "federation_users_dn": "cn=users,dc=example,dc=com",
            "federation_skip_tls_verify": False,
        },
        secret={"federation_bind_password": "secret"},
    )
    skipped = mod.build_rhbk_ldap_config(
        public={
            "federation_ldap_url": "ldap://idm.example.test",
            "federation_bind_dn": "cn=Directory Manager",
            "federation_users_dn": "cn=users,dc=example,dc=com",
            "federation_start_tls": True,
            "federation_skip_tls_verify": True,
        },
        secret={"federation_bind_password": "secret"},
    )
    assert verified["useTruststoreSpi"] == "ldapsOnly"
    assert skipped["startTls"] == "true"
    assert skipped["useTruststoreSpi"] == "never"


def test_overlay_writes_rhbk_verify_ssl_from_skip_tls(tmp_path: Path):
    (tmp_path / "verify").mkdir()
    (tmp_path / "skip").mkdir()
    verified = _run_overlay(
        tmp_path / "verify",
        {
            "skip_tls_verify": False,
            "federation_ldap_url": "ldaps://idm.example.test",
            "federation_bind_dn": "cn=Directory Manager",
            "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=test",
            "federation_bind_password": "pw",
        },
    )
    skipped = _run_overlay(
        tmp_path / "skip",
        {
            "skip_tls_verify": True,
            "federation_ldap_url": "ldaps://idm.example.test",
            "federation_bind_dn": "cn=Directory Manager",
            "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=test",
            "federation_bind_password": "pw",
            "federation_skip_tls_verify": True,
        },
    )
    assert verified["vars"]["rhbk_verify_ssl"] is True
    assert skipped["vars"]["rhbk_verify_ssl"] is False
    assert skipped["vault"]["ldap_config"]["useTruststoreSpi"] == "never"


def test_overlay_rhbk_skip_tls_is_the_same_for_standalone_generation(tmp_path: Path):
    (tmp_path / "aap").mkdir()
    (tmp_path / "standalone").mkdir()
    aap = _run_overlay(
        tmp_path / "aap",
        {"skip_tls_verify": True},
        extra_preflight={"aap": {"enabled": True, "standalone_run": False}},
    )
    standalone = _run_overlay(
        tmp_path / "standalone",
        {"skip_tls_verify": True},
        extra_preflight={"aap": {"enabled": False, "standalone_run": True}},
    )
    assert aap["vars"]["rhbk_verify_ssl"] is False
    assert standalone["vars"]["rhbk_verify_ssl"] is False


def test_overlay_writes_idm_validate_certs_from_skip_tls(tmp_path: Path):
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    (env_dir / "vars_idm.yml").write_text("{}\n", encoding="utf-8")
    preflight = {
        "environment": "t",
        "components": ["idm"],
        "component_options": {"idm": ["idm_dns_install"]},
        "component_config": {
            "idm": {
                "hostname": "idm.example.test",
                "skip_tls_verify": True,
            }
        },
    }
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        env={
            **os.environ,
            "ADO_PREFLIGHT_JSON": str(preflight_path),
            "ADO_ENV_DIR": str(env_dir),
            "ADO_SELECTED_COMPONENTS": '["idm"]',
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    vars_data = yaml.safe_load((env_dir / "vars_idm.yml").read_text(encoding="utf-8"))
    assert vars_data["idm_skip_tls_verify"] is True
    assert vars_data["idm_validate_certs"] is False
    assert vars_data["idm_dns_validate_certs"] is False
