# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for Keycloak LDAP default mapper preservation and sync checks."""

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
FILTER = ROOT / "plugins/filter/rhbk_ldap_mappers.py"
SCRIPT = Path(
    os.environ.get("ADO_OVERLAY_SCRIPT_UNDER_TEST")
    or ROOT / "roles/bootstrap_generate_env_vars/files/overlay_preflight_component_values.py"
)
FEDERATION_TASKS = ROOT / "roles/rhbk_manage_federation/tasks/rhbk_manage_ldap_federation.yml"
MAPPER_SETUP = ROOT / "roles/rhbk_setup_mapper/tasks/rhbk_setup_ldap_user_mappers.yml"
MAPPER_CREATE = ROOT / "roles/rhbk_setup_mapper/tasks/rhbk_create_one_ldap_user_mapper.yml"
FEDERATION_PLAYBOOK = (
    ROOT / "roles/bootstrap_generate_playbook_repo/files/playbooks/rhbk/ado-realm-bootstrap.yml"
)
MAPPER_PLAYBOOK = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/rhbk/ado-setup-mapper-bootstrap.yml"
)


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _names(mappers):
    return [item["name"] for item in mappers]


def test_idm_defaults_include_username_uid_mapper():
    mod = _load(HELPER, "rhbk_ldap_federation")
    mappers = mod.keycloak_default_ldap_user_mappers(
        {
            "vendor": "rhds",
            "usernameLDAPAttribute": "uid",
            "rdnLDAPAttribute": "uid",
            "editMode": "READ_ONLY",
        }
    )
    names = _names(mappers)
    assert names[0] == "username"
    username = mappers[0]
    assert username["providerId"] == "user-attribute-ldap-mapper"
    assert username["config"]["ldap.attribute"] == "uid"
    assert username["config"]["user.model.attribute"] == "username"
    assert "first name" in names
    assert mappers[names.index("first name")]["config"]["ldap.attribute"] == "cn"
    assert "Kerberos principal attribute mapper" in names
    assert "MSAD account controls" not in names
    assert mod.KEYCLOAK_LDAP_MAPPER_BASELINE == "26.2"


def test_generic_ldap_defaults_use_uid_not_freeipa_uuid():
    mod = _load(HELPER, "rhbk_ldap_federation")
    mappers = mod.keycloak_default_ldap_user_mappers(
        {"vendor": "other", "usernameLDAPAttribute": "uid", "rdnLDAPAttribute": "uid"}
    )
    assert mappers[0]["config"]["ldap.attribute"] == "uid"
    assert "full name" not in _names(mappers)


def test_active_directory_read_only_uses_full_name_and_msad():
    mod = _load(HELPER, "rhbk_ldap_federation")
    mappers = mod.keycloak_default_ldap_user_mappers(
        {
            "vendor": "ad",
            "usernameLDAPAttribute": "sAMAccountName",
            "rdnLDAPAttribute": "cn",
            "editMode": "READ_ONLY",
        }
    )
    names = _names(mappers)
    assert mappers[0]["config"]["ldap.attribute"] == "sAMAccountName"
    assert "full name" in names
    assert "MSAD account controls" in names
    assert mappers[names.index("creation date")]["config"]["ldap.attribute"] == "whenCreated"


def test_active_directory_writable_adds_username_cn():
    mod = _load(HELPER, "rhbk_ldap_federation")
    names = _names(
        mod.keycloak_default_ldap_user_mappers(
            {
                "vendor": "ad",
                "usernameLDAPAttribute": "sAMAccountName",
                "rdnLDAPAttribute": "cn",
                "editMode": "WRITABLE",
            }
        )
    )
    assert "username-cn" in names
    assert "full name" not in names


def test_empty_extra_list_keeps_required_defaults():
    mod = _load(HELPER, "rhbk_ldap_federation")
    required = mod.keycloak_default_ldap_user_mappers({"usernameLDAPAttribute": "uid"})
    merged = mod.merge_ldap_user_mappers(required, [])
    assert _names(merged) == _names(required)
    generated = mod.generated_ldap_user_mappers({"usernameLDAPAttribute": "uid"}, [])
    assert "username" in _names(generated)


def test_explicit_extra_mapper_is_preserved_with_defaults():
    mod = _load(HELPER, "rhbk_ldap_federation")
    extra = [
        {
            "name": "employeeNumber",
            "providerId": "user-attribute-ldap-mapper",
            "config": {"ldap.attribute": "employeeNumber"},
        }
    ]
    merged = mod.generated_ldap_user_mappers({"usernameLDAPAttribute": "uid"}, extra)
    names = _names(merged)
    assert "username" in names
    assert "employeeNumber" in names


def test_existing_mapper_does_not_hide_later_missing_mappers():
    mod = _load(HELPER, "rhbk_ldap_federation")
    desired = mod.keycloak_default_ldap_user_mappers({"usernameLDAPAttribute": "uid"})
    existing = [
        {"name": "ldap-group-mapper"},
        {"name": "username"},
        {"name": "custom-phone"},
    ]
    missing = mod.missing_ldap_user_mappers(existing, desired)
    missing_names = _names(missing)
    assert "username" not in missing_names
    assert "last name" in missing_names
    assert "email" in missing_names
    assert "custom-phone" not in missing_names


def test_broken_provider_with_only_group_mapper_needs_username():
    mod = _load(HELPER, "rhbk_ldap_federation")
    existing = [{"name": "ldap-group-mapper"}]
    readiness = mod.ldap_mapper_readiness(
        existing, {"usernameLDAPAttribute": "uid", "rdnLDAPAttribute": "uid"}
    )
    assert readiness["ready"] is False
    assert readiness["username_mapper_present"] is False
    assert "username" in readiness["missing"]
    missing = mod.missing_ldap_user_mappers(
        existing, mod.keycloak_default_ldap_user_mappers({"usernameLDAPAttribute": "uid"})
    )
    assert "username" in _names(missing)


def test_healthy_provider_with_custom_mapper_is_ready_and_idempotent():
    mod = _load(HELPER, "rhbk_ldap_federation")
    cfg = {"usernameLDAPAttribute": "uid", "rdnLDAPAttribute": "uid"}
    existing = (
        [{"name": "ldap-group-mapper"}, {"name": "custom-phone"}]
        + mod.keycloak_default_ldap_user_mappers(cfg)
    )
    readiness = mod.ldap_mapper_readiness(existing, cfg)
    assert readiness["ready"] is True
    missing = mod.missing_ldap_user_mappers(
        existing, mod.merge_ldap_user_mappers(mod.keycloak_default_ldap_user_mappers(cfg), [])
    )
    assert missing == []


def test_sync_http_success_with_33_failed_users_is_failure():
    mod = _load(HELPER, "rhbk_ldap_federation")
    result = mod.parse_ldap_sync_result(
        200,
        {
            "added": 0,
            "updated": 0,
            "removed": 0,
            "failed": 33,
            "status": "0 imported users, 33 failed",
        },
    )
    assert result["http_ok"] is True
    assert result["failed"] == 33
    assert result["ok"] is False


def test_sync_success_and_empty_directory():
    mod = _load(HELPER, "rhbk_ldap_federation")
    imported = mod.parse_ldap_sync_result(
        200, {"added": 33, "updated": 0, "removed": 0, "failed": 0, "status": "33 imported users"}
    )
    empty = mod.parse_ldap_sync_result(
        200, {"added": 0, "updated": 0, "removed": 0, "failed": 0, "status": "0 imported users"}
    )
    already = mod.parse_ldap_sync_result(
        200, {"added": 0, "updated": 33, "removed": 0, "failed": 0}
    )
    assert imported["ok"] is True
    assert empty["ok"] is True
    assert empty["imported"] == 0
    assert already["ok"] is True


def test_sync_status_string_failed_count_without_failed_field():
    mod = _load(HELPER, "rhbk_ldap_federation")
    result = mod.parse_ldap_sync_result(200, {"status": "0 imported users, 33 failed"})
    assert result["failed"] == 33
    assert result["ok"] is False


def test_filter_plugin_loads_helper():
    filt = _load(FILTER, "rhbk_ldap_mappers")
    mappers = filt.rhbk_keycloak_default_ldap_user_mappers({"usernameLDAPAttribute": "uid"})
    assert mappers[0]["name"] == "username"
    parsed = filt.rhbk_parse_ldap_sync_result(
        {"status": 200, "json": {"failed": 33, "added": 0}}
    )
    assert parsed["ok"] is False


def test_federation_and_mapper_tasks_preserve_defaults_without_end_host():
    federation = FEDERATION_TASKS.read_text(encoding="utf-8")
    mapper_setup = MAPPER_SETUP.read_text(encoding="utf-8")
    mapper_create = MAPPER_CREATE.read_text(encoding="utf-8")
    assert "remove_unspecified_mappers: false" in federation
    assert "rhbk_federation_verify_sync" in federation
    assert "rhbk_parse_ldap_sync_result" in federation
    assert "meta: end_host" not in mapper_setup
    assert "meta: end_host" not in mapper_create
    assert "ldap_user_mappers | default([])" in mapper_setup
    assert "rhbk_missing_ldap_user_mappers" in mapper_setup


def test_packaged_playbooks_call_collection_roles():
    federation = FEDERATION_PLAYBOOK.read_text(encoding="utf-8")
    mapper = MAPPER_PLAYBOOK.read_text(encoding="utf-8")
    assert "infra.automation_development_office.rhbk_manage_federation" in federation
    assert "infra.automation_development_office.rhbk_setup_mapper" in mapper


def _run_overlay(tmp_path: Path, rhbk_cfg: dict, extra_preflight: dict | None = None) -> dict:
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    (env_dir / "vault_rhbk.yml").write_text(
        yaml.safe_dump(
            {
                "ldap_config": {
                    "usersDn": "cn=users,cn=accounts,dc=example,dc=test",
                    "bindCredential": "seed-password",
                },
                "ldap_user_mappers": [],
            }
        ),
        encoding="utf-8",
    )
    (env_dir / "vars_rhbk.yml").write_text("{}\n", encoding="utf-8")
    preflight = {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": ["rhbk"]},
        "component_options": {"rhbk": ["federation"]},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {
            "rhbk": {
                "hostname": "keycloak.apps.example.test",
                "realm": "Dev",
                "federation_name": "IDM",
                "federation_provider": "freeipa",
                "federation_ldap_url": "ldap://idm.example.test",
                "federation_bind_dn": "cn=Directory Manager",
                "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=test",
                "federation_bind_password": "new-password",
                **rhbk_cfg,
            }
        },
    }
    if extra_preflight:
        preflight.update(extra_preflight)
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        env={
            **os.environ,
            "ADO_PREFLIGHT_JSON": str(preflight_path),
            "ADO_ENV_DIR": str(env_dir),
            "ADO_SELECTED_COMPONENTS": '["rhbk"]',
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    vault = yaml.safe_load((env_dir / "vault_rhbk.yml").read_text(encoding="utf-8"))
    vars_data = yaml.safe_load((env_dir / "vars_rhbk.yml").read_text(encoding="utf-8"))
    return {"vault": vault, "vars": vars_data}


def test_overlay_empty_ldap_user_mappers_writes_required_defaults(tmp_path: Path):
    out = _run_overlay(tmp_path, {})
    names = [item["name"] for item in out["vault"]["ldap_user_mappers"]]
    assert "username" in names
    assert out["vault"]["ldap_user_mappers"][0]["config"]["ldap.attribute"] == "uid"
    assert out["vars"]["rhbk_federation_verify_sync"] is False
    assert "username" in out["vars"]["ldap_user_mapper_names"]


def test_overlay_explicit_verify_sync_and_custom_mapper(tmp_path: Path):
    # Seed a custom mapper, then overlay.
    env_dir = tmp_path / "custom"
    env_dir.mkdir()
    (env_dir / "env").mkdir()
    (env_dir / "env" / "vault_rhbk.yml").write_text(
        yaml.safe_dump(
            {
                "ldap_config": {"usersDn": "cn=users,cn=accounts,dc=example,dc=test"},
                "ldap_user_mappers": [
                    {
                        "name": "employeeNumber",
                        "providerId": "user-attribute-ldap-mapper",
                        "config": {"ldap.attribute": "employeeNumber"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (env_dir / "env" / "vars_rhbk.yml").write_text("{}\n", encoding="utf-8")
    preflight = {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": ["rhbk"]},
        "component_options": {"rhbk": ["federation"]},
        "component_config": {
            "rhbk": {
                "hostname": "keycloak.apps.example.test",
                "realm": "Dev",
                "federation_provider": "freeipa",
                "federation_ldap_url": "ldap://idm.example.test",
                "federation_bind_dn": "cn=Directory Manager",
                "federation_users_dn": "cn=users,cn=accounts,dc=example,dc=test",
                "federation_bind_password": "pw",
                "federation_verify_sync": True,
            }
        },
    }
    preflight_path = env_dir / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        env={
            **os.environ,
            "ADO_PREFLIGHT_JSON": str(preflight_path),
            "ADO_ENV_DIR": str(env_dir / "env"),
            "ADO_SELECTED_COMPONENTS": '["rhbk"]',
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    vault = yaml.safe_load((env_dir / "env" / "vault_rhbk.yml").read_text(encoding="utf-8"))
    vars_data = yaml.safe_load((env_dir / "env" / "vars_rhbk.yml").read_text(encoding="utf-8"))
    names = [item["name"] for item in vault["ldap_user_mappers"]]
    assert "username" in names
    assert "employeeNumber" in names
    assert vars_data["rhbk_federation_verify_sync"] is True


def test_overlay_generated_federation_vars_match_aap_and_standalone(tmp_path: Path):
    (tmp_path / "aap").mkdir()
    (tmp_path / "standalone").mkdir()
    aap = _run_overlay(
        tmp_path / "aap",
        {"federation_verify_sync": True},
        extra_preflight={"aap": {"enabled": True, "standalone_run": False}},
    )
    standalone = _run_overlay(
        tmp_path / "standalone",
        {"federation_verify_sync": True},
        extra_preflight={"aap": {"enabled": False, "standalone_run": True}},
    )
    assert aap["vars"]["rhbk_federation_verify_sync"] is True
    assert standalone["vars"]["rhbk_federation_verify_sync"] is True
    assert [item["name"] for item in aap["vault"]["ldap_user_mappers"]] == [
        item["name"] for item in standalone["vault"]["ldap_user_mappers"]
    ]
    assert aap["vault"]["ldap_config"]["usernameLDAPAttribute"] == "uid"
    assert standalone["vault"]["ldap_config"]["uuidLDAPAttribute"] == "ipaUniqueID"
