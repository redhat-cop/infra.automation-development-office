# SPDX-License-Identifier: GPL-3.0-or-later
"""Translate Preflight token mapper rows into the Keycloak module schema."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins/filter/rhbk_protocol_mappers.py"
OVERLAY = ROOT / "roles/bootstrap_generate_env_vars/files/overlay_preflight_component_values.py"
DAY2_PLAYBOOK = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/rhbk"
    / "ado-manage-application-token-mappers-bootstrap.yml"
)
SCOPE_TASKS = ROOT / "roles/rhbk_client_scope/tasks/rhbk_create_client_scope.yml"
CREATE_CLIENT = ROOT / "roles/rhbk_client/tasks/rhbk_create_client.yml"
ROLE_MAIN = ROOT / "roles/rhbk_client/tasks/main.yml"
APPLY_MAPPERS = ROOT / "roles/rhbk_client/tasks/rhbk_apply_protocol_mappers.yml"
CREATE_ONE = ROOT / "roles/rhbk_client/tasks/rhbk_create_one_protocol_mapper.yml"

PREFLIGHT_KEYS = {
    "claim",
    "claim_type",
    "claim_value",
    "client_id",
    "full_path",
    "mapper_type",
    "user_attribute",
}


def _load_filter():
    spec = importlib.util.spec_from_file_location("rhbk_protocol_mappers", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _ansible_bin() -> str:
    for candidate in (
        os.environ.get("ANSIBLE_BIN"),
        "/home/chelliot/.venvs/ansible-k8s/bin/ansible",
        shutil.which("ansible"),
    ):
        if candidate and Path(candidate).exists():
            return candidate
    pytest.skip("ansible is required to validate against community.general.keycloak_client")


def _find_keycloak_client_module() -> Path:
    ansible = Path(_ansible_bin())
    search = [
        Path("/usr/lib/python3.14/site-packages/ansible_collections/community/general/plugins/modules/keycloak_client.py"),
        ansible.parent.parent
        / "lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages/ansible_collections/community/general/plugins/modules/keycloak_client.py",
        ROOT / ".ansible/collections/ansible_collections/community/general/plugins/modules/keycloak_client.py",
    ]
    for path in search:
        if path.exists():
            return path
    tarball = Path(
        "/home/chelliot/openshift/git/github-ado/ado-preflight-ui/collections/community-general-13.1.0.tar.gz"
    )
    if tarball.exists():
        extract_dir = Path("/tmp/ado-community-general-13.1.0")
        module_path = extract_dir / "plugins/modules/keycloak_client.py"
        if not module_path.exists():
            extract_dir.mkdir(parents=True, exist_ok=True)
            with tarfile.open(tarball, "r:gz") as archive:
                archive.extractall(extract_dir)
        if module_path.exists():
            return module_path
    pytest.skip("community.general.keycloak_client module file was not found")


def _module_mapper_suboptions(module_path: Path) -> set[str]:
    text = module_path.read_text(encoding="utf-8")
    match = re.search(r"protmapper_spec\s*=\s*dict\((.*?)\)\n", text, re.S)
    assert match, "keycloak_client.py does not define protmapper_spec"
    keys = set(re.findall(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", match.group(1), re.M))
    assert keys, "protmapper_spec is empty"
    return keys


def _run_overlay(tmp_path: Path, rhbk_cfg: dict) -> dict:
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    (env_dir / "vault_rhbk.yml").write_text("{}\n", encoding="utf-8")
    (env_dir / "vars_rhbk.yml").write_text("{}\n", encoding="utf-8")
    preflight = {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": ["rhbk"]},
        "component_options": {"rhbk": ["client_mappers"]},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {
            "rhbk": {
                "hostname": "keycloak.apps.example.test",
                "realm": "rhdev",
                **rhbk_cfg,
            }
        },
    }
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    env = {
        **os.environ,
        "ADO_PREFLIGHT_JSON": str(preflight_path),
        "ADO_ENV_DIR": str(env_dir),
        "ADO_SELECTED_COMPONENTS": '["rhbk"]',
    }
    result = subprocess.run(
        [sys.executable, str(OVERLAY)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    return yaml.safe_load((env_dir / "vars_rhbk.yml").read_text(encoding="utf-8"))


def _assert_native(mapper: dict, allowed: set[str]) -> None:
    assert set(mapper) <= allowed
    assert PREFLIGHT_KEYS.isdisjoint(mapper)
    assert mapper["name"]
    assert mapper["protocolMapper"]
    assert isinstance(mapper["config"], dict)
    assert "client_id" not in mapper


def test_group_membership_matches_openshift_example() -> None:
    mod = _load_filter()
    native = mod.rhbk_native_protocol_mappers(
        [
            {
                "client_id": "OpenshiftDev",
                "name": "groups",
                "mapper_type": "oidc-group-membership-mapper",
                "claim": "groups",
                "claim_type": "String",
                "full_path": False,
                "user_attribute": "",
                "claim_value": "",
                "protocol": "openid-connect",
            }
        ]
    )
    assert native == [
        {
            "name": "groups",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-group-membership-mapper",
            "config": {
                "claim.name": "groups",
                "jsonType.label": "String",
                "access.token.claim": "true",
                "id.token.claim": "true",
                "userinfo.token.claim": "true",
                "full.path": "false",
            },
        }
    ]


def test_all_exposed_mapper_types_and_full_path() -> None:
    mod = _load_filter()
    native = mod.rhbk_native_protocol_mappers(
        [
            {
                "name": "groups-path",
                "mapper_type": "oidc-group-membership-mapper",
                "claim": "groups",
                "claim_type": "String",
                "full_path": True,
            },
            {
                "name": "username",
                "mapper_type": "oidc-usermodel-property-mapper",
                "claim": "preferred_username",
                "claim_type": "String",
                "user_attribute": "username",
            },
            {
                "name": "department",
                "mapper_type": "oidc-usermodel-attribute-mapper",
                "claim": "department",
                "claim_type": "String",
                "user_attribute": "department",
            },
            {
                "name": "policy",
                "mapper_type": "oidc-hardcoded-claim-mapper",
                "claim": "policy",
                "claim_type": "String",
                "claim_value": "consoleAdmin",
            },
        ]
    )
    assert native[0]["config"]["full.path"] == "true"
    assert native[1]["config"]["user.attribute"] == "username"
    assert native[2]["protocolMapper"] == "oidc-usermodel-attribute-mapper"
    assert native[3]["config"]["claim.value"] == "consoleAdmin"


def test_native_minio_mapper_is_preserved() -> None:
    mod = _load_filter()
    source = {
        "name": "minio-policy",
        "protocol": "openid-connect",
        "protocolMapper": "oidc-hardcoded-claim-mapper",
        "config": {
            "claim.value": "consoleAdmin",
            "claim.name": "policy",
            "jsonType.label": "String",
            "id.token.claim": "true",
            "access.token.claim": "true",
            "userinfo.token.claim": "true",
        },
    }
    native = mod.rhbk_native_protocol_mappers([source])
    assert native[0]["config"]["claim.value"] == "consoleAdmin"
    assert mod.rhbk_native_protocol_mappers(native) == native


def test_unsupported_mapper_is_rejected() -> None:
    mod = _load_filter()
    with pytest.raises(mod.AnsibleFilterError, match="unsupported mapper type"):
        mod.rhbk_native_protocol_mappers(
            [{"name": "bad", "mapper_type": "oidc-script-based-protocol-mapper"}]
        )
    with pytest.raises(mod.AnsibleFilterError, match="hardcoded claim value"):
        mod.rhbk_native_protocol_mappers(
            [
                {
                    "name": "policy",
                    "mapper_type": "oidc-hardcoded-claim-mapper",
                    "claim": "policy",
                }
            ]
        )


def test_translated_mappers_match_installed_module_spec() -> None:
    allowed = _module_mapper_suboptions(_find_keycloak_client_module())
    assert allowed == {
        "config",
        "consentRequired",
        "consentText",
        "id",
        "name",
        "protocol",
        "protocolMapper",
    }
    mod = _load_filter()
    native = mod.rhbk_native_protocol_mappers(
        [
            {
                "client_id": "OpenshiftDev",
                "name": "groups",
                "mapper_type": "oidc-group-membership-mapper",
                "protocolMapper": "oidc-group-membership-mapper",
                "claim": "groups",
                "claim_type": "String",
                "full_path": False,
                "user_attribute": "",
                "claim_value": "",
            }
        ]
    )
    for mapper in native:
        _assert_native(mapper, allowed)


def test_overlay_generated_vars_translate_for_multiple_clients(tmp_path: Path) -> None:
    allowed = _module_mapper_suboptions(_find_keycloak_client_module())
    vars_data = _run_overlay(
        tmp_path,
        {
            "application_token_mappers": [
                {
                    "client_id": "OpenshiftDev",
                    "name": "groups",
                    "mapper_type": "oidc-group-membership-mapper",
                    "claim": "groups",
                    "claim_type": "String",
                    "full_path": False,
                },
                {
                    "client_id": "OpenshiftDev",
                    "name": "username",
                    "mapper_type": "oidc-usermodel-property-mapper",
                    "claim": "preferred_username",
                    "claim_type": "String",
                    "user_attribute": "username",
                },
                {
                    "client_id": "grafana-client",
                    "name": "email",
                    "mapper_type": "oidc-usermodel-property-mapper",
                    "claim": "email",
                    "claim_type": "String",
                    "user_attribute": "email",
                },
            ]
        },
    )
    generated = vars_data.get("rhbk_application_token_mappers") or []
    assert {row["client_id"] for row in generated} == {"OpenshiftDev", "grafana-client"}
    mod = _load_filter()
    by_client = {}
    for row in generated:
        by_client.setdefault(row["client_id"], []).append(row)
    for client_id, rows in by_client.items():
        native = mod.rhbk_native_protocol_mappers(rows)
        assert native
        for mapper in native:
            _assert_native(mapper, allowed)
        assert all("client_id" not in mapper for mapper in native)


def test_day2_playbook_is_mappers_only_and_role_translates_first() -> None:
    playbook = DAY2_PLAYBOOK.read_text(encoding="utf-8")
    assert "rhbk_client_mappers_only: true" in playbook
    assert "rhbk_attach_default_client_scopes: false" in playbook
    main = ROLE_MAIN.read_text(encoding="utf-8")
    assert main.index("Translate protocol mappers before Keycloak mutation") < main.index(
        "Create RHBK Client"
    )
    assert "not (rhbk_client_mappers_only | default(false) | bool)" in main
    create = CREATE_CLIENT.read_text(encoding="utf-8")
    assert "module-args" in create
    assert "UNSUPPORTED PARAMETERS" in create
    apply_text = APPLY_MAPPERS.read_text(encoding="utf-8")
    assert "was not found" in apply_text
    assert "Create missing client protocol mappers" in apply_text
    one = CREATE_ONE.read_text(encoding="utf-8")
    assert "protocolMapper:" in one
    assert "claim:" not in one
    assert "mapper_type" not in one
    assert "client_id" not in one


def test_shared_client_scopes_already_posts_native_mapper_schema() -> None:
    text = SCOPE_TASKS.read_text(encoding="utf-8")
    assert "ansible.builtin.uri:" in text
    assert 'protocolMapper: "oidc-group-membership-mapper"' in text
    assert '"claim.name":' in text
    assert '"full.path": "false"' in text
    mapper_block = text[text.index("Add groups protocol mapper to client scope") :]
    assert "mapper_type" not in mapper_block
    assert "client_id" not in mapper_block
    assert "claim_type:" not in mapper_block


def _collections_root(tmp_path: Path) -> Path:
    collections = tmp_path / "ansible_collections"
    dest = collections / "infra" / "automation_development_office"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.symlink_to(ROOT, target_is_directory=True)
    module = _find_keycloak_client_module()
    general_root = module.parents[2]
    general_dest = collections / "community" / "general"
    general_dest.parent.mkdir(parents=True, exist_ok=True)
    if not general_dest.exists():
        general_dest.symlink_to(general_root, target_is_directory=True)
    return tmp_path


def _run_ansible(tmp_path: Path, playbook: Path, extra: dict | None = None) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "ANSIBLE_COLLECTIONS_PATH": str(_collections_root(tmp_path)),
        "ANSIBLE_LOCAL_TEMP": str(tmp_path / "ansible-local"),
        "ANSIBLE_RETRY_FILES_ENABLED": "0",
        "ANSIBLE_CONNECTION": "local",
        "XDG_CACHE_HOME": "/tmp/ado-xdg-cache",
    }
    ansible_bin = Path(_ansible_bin())
    playbook_bin = ansible_bin.with_name("ansible-playbook")
    cmd = [str(playbook_bin if playbook_bin.exists() else ansible_bin), str(playbook)]
    if extra:
        cmd.extend(["-e", json.dumps(extra)])
    return subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)


def test_role_translation_and_real_module_reject_raw_preflight_fields(tmp_path: Path) -> None:
    playbook = tmp_path / "mapper-schema.yml"
    playbook.write_text(
        """
- name: Translate then call the real Keycloak client module
  hosts: localhost
  gather_facts: false
  collections:
    - infra.automation_development_office
    - community.general
  vars:
    raw_mappers:
      - client_id: OpenshiftDev
        name: groups
        mapper_type: oidc-group-membership-mapper
        protocolMapper: oidc-group-membership-mapper
        claim: groups
        claim_type: String
        claim_value: ""
        full_path: false
        user_attribute: ""
        protocol: openid-connect
  tasks:
    - name: Translate generated mapper rows
      ansible.builtin.set_fact:
        native_mappers: "{{ raw_mappers | infra.automation_development_office.rhbk_native_protocol_mappers }}"

    - name: Call module with untranslated Preflight mapper fields
      community.general.keycloak_client:
        auth_keycloak_url: http://127.0.0.1:1
        auth_realm: master
        auth_username: admin
        auth_password: unused
        realm: rhdev
        client_id: OpenshiftDev
        protocol_mappers: "{{ raw_mappers }}"
      register: raw_result
      ignore_errors: true

    - name: Call module with translated mapper fields
      community.general.keycloak_client:
        auth_keycloak_url: http://127.0.0.1:1
        auth_realm: master
        auth_username: admin
        auth_password: unused
        realm: rhdev
        client_id: OpenshiftDev
        protocol_mappers: "{{ native_mappers }}"
      register: native_result
      ignore_errors: true

    - name: Record module validation results
      ansible.builtin.copy:
        dest: "{{ result_path }}"
        content: "{{ {'raw': raw_result.msg, 'native': native_result.msg, 'translated': native_mappers} | to_nice_json }}"
""".lstrip(),
        encoding="utf-8",
    )
    result_path = tmp_path / "module-result.json"
    run = _run_ansible(tmp_path, playbook, {"result_path": str(result_path)})
    assert run.returncode == 0, run.stdout + run.stderr
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert "Unsupported parameters" in payload["raw"]
    assert "protocol_mappers.claim" in payload["raw"]
    assert "Unsupported parameters" not in payload["native"]
    assert "protocol_mappers.claim" not in payload["native"]
    native = payload["translated"][0]
    assert "client_id" not in native
    assert native["protocolMapper"] == "oidc-group-membership-mapper"
    assert native["config"]["claim.name"] == "groups"


def test_role_normalize_translates_preflight_mapper_rows(tmp_path: Path) -> None:
    playbook = tmp_path / "translate-mapper.yml"
    playbook.write_text(
        """
- name: Translate Preflight mapper rows in rhbk_client
  hosts: localhost
  gather_facts: false
  collections:
    - infra.automation_development_office
  vars:
    rhbk_protocol_mappers:
      - client_id: OpenshiftDev
        name: groups
        mapper_type: oidc-group-membership-mapper
        claim: groups
        claim_type: String
        full_path: false
  tasks:
    - name: Translate
      ansible.builtin.include_role:
        name: infra.automation_development_office.rhbk_client
        tasks_from: rhbk_normalize_protocol_mappers.yml

    - name: Record translated mappers
      ansible.builtin.copy:
        dest: "{{ result_path }}"
        content: "{{ rhbk_translated_protocol_mappers | to_nice_json }}"
""".lstrip(),
        encoding="utf-8",
    )
    result_path = tmp_path / "translated.json"
    run = _run_ansible(tmp_path, playbook, {"result_path": str(result_path)})
    assert run.returncode == 0, run.stdout + run.stderr
    native = json.loads(result_path.read_text(encoding="utf-8"))
    assert native[0]["protocolMapper"] == "oidc-group-membership-mapper"
    assert native[0]["config"]["claim.name"] == "groups"
    assert native[0]["config"]["full.path"] == "false"
    assert "client_id" not in native[0]


def test_include_role_vars_do_not_send_preflight_fields_to_module(tmp_path: Path) -> None:
    playbook = tmp_path / "include-role-vars.yml"
    playbook.write_text(
        """
- name: Day 2 style include_role vars must not reach the module untranslated
  hosts: localhost
  gather_facts: false
  collections:
    - infra.automation_development_office
    - community.general
  tasks:
    - name: Create client with include_role mapper vars
      ansible.builtin.include_role:
        name: infra.automation_development_office.rhbk_client
      vars:
        rhbk_hostname: 127.0.0.1
        rhbk_host: 127.0.0.1
        rhbk_keycloak_base_url: http://127.0.0.1:1
        rhbk_admin_user: admin
        rhbk_admin_password: unused
        rhbk_realm: rhdev
        rhbk_client: OpenshiftDev
        rhbk_verify_ssl: false
        rhbk_no_log: false
        rhbk_attach_default_client_scopes: false
        state: present
        rhbk_protocol_mappers:
          - client_id: OpenshiftDev
            name: groups
            mapper_type: oidc-group-membership-mapper
            protocolMapper: oidc-group-membership-mapper
            claim: groups
            claim_type: String
            claim_value: ""
            full_path: false
            user_attribute: ""
            protocol: openid-connect
      register: role_result
      ignore_errors: true

    - name: Record role failure text
      ansible.builtin.copy:
        dest: "{{ result_path }}"
        content: "{{ role_result | to_nice_json }}"
""".lstrip(),
        encoding="utf-8",
    )
    result_path = tmp_path / "include-role-result.json"
    run = _run_ansible(tmp_path, playbook, {"result_path": str(result_path)})
    combined = run.stdout + run.stderr
    if result_path.exists():
        combined += result_path.read_text(encoding="utf-8")
    assert "Translate protocol mappers into the native Keycloak schema" in combined
    assert "Unsupported parameters" not in combined
    assert "protocol_mappers.claim" not in combined
    assert "protocol_mappers.client_id" not in combined
    assert "Failed to create or update Keycloak client" in combined
    assert "Failure category: unreachable" in combined


def test_mappers_only_path_skips_client_create(tmp_path: Path) -> None:
    playbook = tmp_path / "mappers-only.yml"
    playbook.write_text(
        """
- name: Day 2 mappers-only must not recreate the client
  hosts: localhost
  gather_facts: false
  collections:
    - infra.automation_development_office
  tasks:
    - name: Apply mappers only
      ansible.builtin.include_role:
        name: infra.automation_development_office.rhbk_client
      vars:
        state: present
        rhbk_hostname: 127.0.0.1
        rhbk_host: 127.0.0.1
        rhbk_keycloak_base_url: http://127.0.0.1:1
        rhbk_admin_user: admin
        rhbk_admin_password: unused
        rhbk_realm: rhdev
        rhbk_client: OpenshiftDev
        rhbk_verify_ssl: false
        rhbk_no_log: false
        rhbk_client_mappers_only: true
        rhbk_attach_default_client_scopes: false
        rhbk_protocol_mappers:
          - client_id: OpenshiftDev
            name: groups
            mapper_type: oidc-group-membership-mapper
            claim: groups
            full_path: false
      ignore_errors: true
""".lstrip(),
        encoding="utf-8",
    )
    run = _run_ansible(tmp_path, playbook)
    combined = run.stdout + run.stderr
    assert "Create or update Keycloak client] ***\nskipping:" in combined.replace("\r", "")
    assert "Translate protocol mappers into the native Keycloak schema" in combined
    assert "Login to RHBK and get admin token for protocol mappers" in combined
    assert "Unsupported parameters" not in combined


def test_role_normalize_rejects_unsupported_mapper_before_api(tmp_path: Path) -> None:
    playbook = tmp_path / "reject-mapper.yml"
    playbook.write_text(
        """
- name: Reject unsupported mapper before Keycloak
  hosts: localhost
  gather_facts: false
  collections:
    - infra.automation_development_office
  vars:
    rhbk_protocol_mappers:
      - name: bad
        mapper_type: oidc-script-based-protocol-mapper
  tasks:
    - name: Translate
      ansible.builtin.include_role:
        name: infra.automation_development_office.rhbk_client
        tasks_from: rhbk_normalize_protocol_mappers.yml
""".lstrip(),
        encoding="utf-8",
    )
    run = _run_ansible(tmp_path, playbook)
    assert run.returncode != 0
    combined = run.stdout + run.stderr
    assert "unsupported mapper type" in combined
    assert "127.0.0.1" not in combined
