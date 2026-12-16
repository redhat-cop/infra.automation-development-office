"""RHBK Install vs Day-2 execution-scope integrity.

Install must not run realm / federation / mapper / client / IdP.
Each Step 4 option maps to its dedicated playbook. Instrumented ansible runs
prove the roles that execute for Install-only and Install+Realm.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
PLAYBOOKS = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/rhbk"
)
DEPLOY = PLAYBOOKS / "ado-deploy-and-configure-bootstrap.yml"
ORCHESTRATE = PLAYBOOKS / "ado-rhbk-orchestrate-bootstrap.yml"
REALM = PLAYBOOKS / "ado-manage-realm-bootstrap.yml"
FEDERATION = PLAYBOOKS / "ado-realm-bootstrap.yml"
MAPPER = PLAYBOOKS / "ado-setup-mapper-bootstrap.yml"
CLIENT = PLAYBOOKS / "ado-manage-client-bootstrap.yml"
IDP = PLAYBOOKS / "ado-manage-entraid-idp.yml"
SCOPES = PLAYBOOKS / "ado-manage-client-scope-bootstrap.yml"
VAULT_TMPL = (
    ROOT
    / "roles/bootstrap_generate_env_vars/templates/component_vault.yml.j2"
)
OVERLAY = ROOT / "roles/bootstrap_generate_env_vars/files/overlay_preflight_component_values.py"
ANSIBLE = shutil.which("ansible-playbook") or "/usr/bin/ansible-playbook"

DAY2_FORBIDDEN_IN_DEPLOY = (
    "rhbk_realm",
    "rhbk_manage_federation",
    "rhbk_setup_mapper",
    "rhbk_client",
)


def _role_names(playbook: Path) -> list[str]:
    data = yaml.safe_load(playbook.read_text(encoding="utf-8"))
    names: list[str] = []
    for play in data or []:
        for role in play.get("roles") or []:
            if isinstance(role, str):
                names.append(role.split(".")[-1])
            elif isinstance(role, dict):
                names.append(str(role.get("role", "")).split(".")[-1])
        for task in play.get("tasks") or []:
            if not isinstance(task, dict):
                continue
            inc = task.get("ansible.builtin.include_role") or task.get("include_role")
            if isinstance(inc, dict) and inc.get("name"):
                names.append(str(inc["name"]).split(".")[-1])
    return names


def test_deploy_playbook_is_install_only() -> None:
    text = DEPLOY.read_text(encoding="utf-8")
    roles = _role_names(DEPLOY)
    assert "install_rhbk" in roles
    assert "ocp_namespace" in roles
    for forbidden in DAY2_FORBIDDEN_IN_DEPLOY:
        assert forbidden not in roles, f"Deploy must not include {forbidden}"
        assert forbidden not in text
    assert "Configure RHBK realm" not in text
    assert "Configure RHBK LDAP federation" not in text
    assert "Configure RHBK LDAP mappers" not in text
    assert "keycloak_login_events_exporter" not in text
    assert "Login-events exporter is Day-2" in text


def test_realm_playbook_is_realm_only() -> None:
    roles = _role_names(REALM)
    assert roles == ["rhbk_realm"] or set(roles) == {"rhbk_realm"}
    assert "rhbk_manage_federation" not in roles


def test_federation_playbook_does_not_imply_realm_by_default() -> None:
    text = FEDERATION.read_text(encoding="utf-8")
    assert "rhbk_manage_federation" in text
    assert "rhbk_federation_playbook_include_realm" in text
    assert "default(false)" in text
    # Realm role only behind the compatibility flag.
    assert "rhbk_realm" in text
    data = yaml.safe_load(text)
    tasks = (data[0].get("tasks") or [])
    realm_task = next(
        t for t in tasks
        if "realm" in str(t.get("name", "")).lower()
    )
    when = realm_task.get("when")
    assert when is not None
    assert "rhbk_federation_playbook_include_realm" in str(when)


def test_vault_template_does_not_seed_lab_ldap() -> None:
    text = VAULT_TMPL.read_text(encoding="utf-8")
    assert "idm.server.lab" not in text
    assert "cn=Directory Manager" not in text
    assert "ldap_config: {}" in text


def test_option_to_playbook_matrix() -> None:
    """Each Preflight option maps to a distinct authorized playbook seed."""
    mapping = {
        "install": DEPLOY,
        "realm": REALM,
        "federation": FEDERATION,
        "group_mapper": MAPPER,
        "client": CLIENT,
        "idp": IDP,
        "client_scopes": SCOPES,
        "client_mappers": MAPPER,
    }
    for option, path in mapping.items():
        assert path.is_file(), f"Missing playbook for {option}: {path}"
    assert ORCHESTRATE.is_file()
    orch = ORCHESTRATE.read_text(encoding="utf-8")
    assert "import_playbook: ado-deploy-and-configure-bootstrap.yml" in orch
    assert "import_playbook: ado-manage-realm-bootstrap.yml" in orch
    assert "rhbk_selected_options" in orch
    assert "include_role" not in orch  # thin orchestrator — no direct roles


@pytest.mark.skipif(not Path(ANSIBLE).exists(), reason="ansible-playbook not installed")
def test_orchestrator_install_plus_realm_imports_only_those_children(tmp_path: Path) -> None:
    """Parent import_playbook respects rhbk_selected_options selection isolation."""
    log_file = tmp_path / "roles.log"
    roles_dir = tmp_path / "roles"
    for name in (
        "bootstrap_resolve_component",
        "install_rhbk",
        "ocp_namespace",
        "ocp_operatorgroups",
        "ocp_operator_subscription",
        "ocp_wait_operator",
        "ocp_wait_pods",
        "ocp_routes",
        "keycloak_login_events_exporter",
        "rhbk_realm",
        "rhbk_manage_federation",
        "rhbk_setup_mapper",
        "rhbk_client",
    ):
        _write_stub_role(roles_dir, name, log_file)

    playbooks_dir = tmp_path / "playbooks" / "rhbk"
    playbooks_dir.mkdir(parents=True)
    (playbooks_dir / "ado-rhbk-api-pre_tasks.yml").write_text(
        "---\n- name: stub\n  ansible.builtin.debug:\n    msg: ok\n",
        encoding="utf-8",
    )

    def _strip_vars(text: str) -> str:
        return _rewrite_fqcn(text).replace(
            "vars_files:\n"
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/infra_config_vars.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_openshift.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_{{ component }}.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vars_{{ component }}.yml"\n',
            "vars_files: []\n",
        )

    (playbooks_dir / "ado-deploy-and-configure-bootstrap.yml").write_text(
        _strip_vars(DEPLOY.read_text(encoding="utf-8")), encoding="utf-8"
    )
    (playbooks_dir / "ado-manage-realm-bootstrap.yml").write_text(
        _strip_vars(REALM.read_text(encoding="utf-8")), encoding="utf-8"
    )
    # Stub remaining children so import_playbook when:false still parses.
    for name, src in (
        ("ado-install-rhbk-standalone-bootstrap.yml", "---\n- hosts: localhost\n  gather_facts: false\n  tasks: []\n"),
        ("ado-realm-bootstrap.yml", "---\n- hosts: localhost\n  gather_facts: false\n  tasks: []\n"),
        ("ado-manage-entraid-idp.yml", "---\n- hosts: localhost\n  gather_facts: false\n  tasks: []\n"),
        ("ado-manage-client-scope-bootstrap.yml", "---\n- hosts: localhost\n  gather_facts: false\n  tasks: []\n"),
        ("ado-setup-mapper-bootstrap.yml", "---\n- hosts: localhost\n  gather_facts: false\n  tasks: []\n"),
        ("ado-manage-client-bootstrap.yml", "---\n- hosts: localhost\n  gather_facts: false\n  tasks: []\n"),
        ("ado-rhbk-login-events-exporter-bootstrap.yml", "---\n- hosts: localhost\n  gather_facts: false\n  tasks: []\n"),
    ):
        (playbooks_dir / name).write_text(src, encoding="utf-8")
    (playbooks_dir / "ado-rhbk-orchestrate-bootstrap.yml").write_text(
        ORCHESTRATE.read_text(encoding="utf-8"), encoding="utf-8"
    )

    cfg = tmp_path / "ansible.cfg"
    cfg.write_text(
        f"[defaults]\nroles_path = {roles_dir}\nhost_key_checking = False\ninterpreter_python = auto_silent\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "ANSIBLE_CONFIG": str(cfg),
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_HOME": str(tmp_path / "ah"),
    }
    proc = subprocess.run(
        [
            ANSIBLE,
            str(playbooks_dir / "ado-rhbk-orchestrate-bootstrap.yml"),
            "-e",
            "env=dev",
            "-e",
            "state=present",
            "-e",
            '{"rhbk_selected_options":["install","realm"]}',
            "-e",
            "keycloak_login_events_exporter_enabled=false",
            "-e",
            "host=https://api.example.test:6443",
            "-e",
            "token=unused",
            "-e",
            "verify_ssl=false",
            "-e",
            "apps_domain=apps.example.test",
            "-e",
            "rhbk_hostname=keycloak.apps.example.test",
            "-e",
            "rhbk_admin_user=admin",
            "-e",
            "rhbk_admin_password=x",
            "-e",
            "rhbk_realm=rhdev",
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        cwd=str(tmp_path),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert "rhbk_realm" in lines
    assert "install_rhbk" in lines or "install_rhbk.guard_and_resolve_db_credentials" in lines
    for forbidden in ("rhbk_manage_federation", "rhbk_setup_mapper", "rhbk_client"):
        assert forbidden not in lines, f"orchestrator ran {forbidden}: {lines}"


@pytest.mark.skipif(not Path(ANSIBLE).exists(), reason="ansible-playbook not installed")
def test_orchestrator_child_failure_stops_later_imports(tmp_path: Path) -> None:
    """Failed Install child must prevent subsequent Realm import (Ansible default)."""
    log_file = tmp_path / "roles.log"
    roles_dir = tmp_path / "roles"
    for name in (
        "bootstrap_resolve_component",
        "install_rhbk",
        "ocp_namespace",
        "ocp_operatorgroups",
        "ocp_operator_subscription",
        "ocp_wait_operator",
        "ocp_wait_pods",
        "ocp_routes",
        "keycloak_login_events_exporter",
        "rhbk_realm",
    ):
        _write_stub_role(roles_dir, name, log_file)

    # Force Install path to fail after recording.
    install_main = roles_dir / "install_rhbk" / "tasks" / "main.yml"
    install_main.write_text(
        textwrap.dedent(
            f"""
            ---
            - name: Record install_rhbk
              ansible.builtin.lineinfile:
                path: {log_file}
                line: "install_rhbk"
                create: true
            - name: Fail Install child
              ansible.builtin.fail:
                msg: intentional install failure for propagation test
            """
        ),
        encoding="utf-8",
    )

    playbooks_dir = tmp_path / "playbooks" / "rhbk"
    playbooks_dir.mkdir(parents=True)
    (playbooks_dir / "ado-rhbk-api-pre_tasks.yml").write_text(
        "---\n- name: stub\n  ansible.builtin.debug:\n    msg: ok\n",
        encoding="utf-8",
    )

    def _strip_vars(text: str) -> str:
        return _rewrite_fqcn(text).replace(
            "vars_files:\n"
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/infra_config_vars.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_openshift.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_{{ component }}.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vars_{{ component }}.yml"\n',
            "vars_files: []\n",
        )

    (playbooks_dir / "ado-deploy-and-configure-bootstrap.yml").write_text(
        _strip_vars(DEPLOY.read_text(encoding="utf-8")), encoding="utf-8"
    )
    (playbooks_dir / "ado-manage-realm-bootstrap.yml").write_text(
        _strip_vars(REALM.read_text(encoding="utf-8")), encoding="utf-8"
    )
    for name in (
        "ado-install-rhbk-standalone-bootstrap.yml",
        "ado-realm-bootstrap.yml",
        "ado-manage-entraid-idp.yml",
        "ado-manage-client-scope-bootstrap.yml",
        "ado-setup-mapper-bootstrap.yml",
        "ado-manage-client-bootstrap.yml",
        "ado-rhbk-login-events-exporter-bootstrap.yml",
    ):
        (playbooks_dir / name).write_text(
            "---\n- hosts: localhost\n  gather_facts: false\n  tasks: []\n",
            encoding="utf-8",
        )
    (playbooks_dir / "ado-rhbk-orchestrate-bootstrap.yml").write_text(
        ORCHESTRATE.read_text(encoding="utf-8"), encoding="utf-8"
    )

    cfg = tmp_path / "ansible.cfg"
    cfg.write_text(
        f"[defaults]\nroles_path = {roles_dir}\nhost_key_checking = False\ninterpreter_python = auto_silent\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "ANSIBLE_CONFIG": str(cfg),
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_HOME": str(tmp_path / "ah"),
    }
    proc = subprocess.run(
        [
            ANSIBLE,
            str(playbooks_dir / "ado-rhbk-orchestrate-bootstrap.yml"),
            "-e", "env=dev",
            "-e", "state=present",
            "-e", '{"rhbk_selected_options":["install","realm"]}',
            "-e", "keycloak_login_events_exporter_enabled=false",
            "-e", "host=https://api.example.test:6443",
            "-e", "token=unused",
            "-e", "verify_ssl=false",
            "-e", "apps_domain=apps.example.test",
            "-e", "rhbk_hostname=keycloak.apps.example.test",
            "-e", "rhbk_admin_user=admin",
            "-e", "rhbk_admin_password=x",
            "-e", "rhbk_realm=rhdev",
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        cwd=str(tmp_path),
    )
    assert proc.returncode != 0, proc.stdout + proc.stderr
    lines = log_file.read_text(encoding="utf-8").splitlines() if log_file.exists() else []
    assert "install_rhbk" in lines
    assert "rhbk_realm" not in lines, f"Realm ran after Install failure: {lines}"


def _write_stub_role(roles_dir: Path, name: str, log_file: Path) -> None:
    role = roles_dir / name
    (role / "tasks").mkdir(parents=True)
    (role / "meta").mkdir(parents=True)
    (role / "meta" / "main.yml").write_text("galaxy_info: {}\ndependencies: []\n", encoding="utf-8")
    (role / "tasks" / "main.yml").write_text(
        textwrap.dedent(
            f"""
            ---
            - name: Record {name}
              ansible.builtin.lineinfile:
                path: {log_file}
                line: "{name}"
                create: true
            """
        ),
        encoding="utf-8",
    )
    # install_rhbk also has guard_and_resolve_db_credentials.yml
    if name == "install_rhbk":
        (role / "tasks" / "guard_and_resolve_db_credentials.yml").write_text(
            textwrap.dedent(
                f"""
                ---
                - name: Record install_rhbk guard
                  ansible.builtin.lineinfile:
                    path: {log_file}
                    line: "install_rhbk.guard_and_resolve_db_credentials"
                    create: true
                - name: Pin stub password
                  ansible.builtin.set_fact:
                    ocp_rhbk_db_password_effective: stub-db-password
                    ocp_rhbk_db_user_effective: keycloak
                """
            ),
            encoding="utf-8",
        )


def _rewrite_fqcn(playbook_text: str) -> str:
    return playbook_text.replace(
        "infra.automation_development_office.",
        "",
    )


@pytest.mark.skipif(not Path(ANSIBLE).exists(), reason="ansible-playbook not installed")
def test_instrumented_install_only_skips_day2(tmp_path: Path) -> None:
    log_file = tmp_path / "roles.log"
    roles_dir = tmp_path / "roles"
    for name in (
        "bootstrap_resolve_component",
        "install_rhbk",
        "ocp_namespace",
        "ocp_operatorgroups",
        "ocp_operator_subscription",
        "ocp_wait_operator",
        "ocp_wait_pods",
        "ocp_routes",
        "keycloak_login_events_exporter",
        "rhbk_realm",
        "rhbk_manage_federation",
        "rhbk_setup_mapper",
    ):
        _write_stub_role(roles_dir, name, log_file)

    gv = tmp_path / "group_vars" / "all" / "dev"
    gv.mkdir(parents=True)
    for name in ("infra_config_vars.yml", "vault_openshift.yml", "vault_rhbk.yml", "vars_rhbk.yml"):
        (gv / name).write_text("{}\n", encoding="utf-8")

    playbooks_dir = tmp_path / "playbooks" / "rhbk"
    playbooks_dir.mkdir(parents=True)
    deploy_text = _rewrite_fqcn(DEPLOY.read_text(encoding="utf-8"))
    # Drop vars_files that need OpenShift env; stubs do not need them.
    deploy_text = deploy_text.replace(
        "vars_files:\n"
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/infra_config_vars.yml"\n'
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_openshift.yml"\n'
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_{{ component }}.yml"\n'
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vars_{{ component }}.yml"\n',
        "vars_files: []\n",
    )
    (playbooks_dir / "ado-deploy-and-configure-bootstrap.yml").write_text(
        deploy_text, encoding="utf-8"
    )

    cfg = tmp_path / "ansible.cfg"
    cfg.write_text(
        f"[defaults]\nroles_path = {roles_dir}\nhost_key_checking = False\ninterpreter_python = auto_silent\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "ANSIBLE_CONFIG": str(cfg),
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_HOME": str(tmp_path / "ah"),
    }
    proc = subprocess.run(
        [
            ANSIBLE,
            str(playbooks_dir / "ado-deploy-and-configure-bootstrap.yml"),
            "-e",
            "env=dev",
            "-e",
            "state=present",
            "-e",
            "keycloak_login_events_exporter_enabled=false",
            "-e",
            "host=https://api.example.test:6443",
            "-e",
            "token=unused",
            "-e",
            "verify_ssl=false",
            "-e",
            "apps_domain=apps.example.test",
        ],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        cwd=str(tmp_path),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = log_file.read_text(encoding="utf-8").splitlines() if log_file.exists() else []
    assert "install_rhbk" in lines or "install_rhbk.guard_and_resolve_db_credentials" in lines
    assert "ocp_namespace" in lines
    for forbidden in ("rhbk_realm", "rhbk_manage_federation", "rhbk_setup_mapper"):
        assert forbidden not in lines, f"Install-only ran Day-2 role {forbidden}: {lines}"


@pytest.mark.skipif(not Path(ANSIBLE).exists(), reason="ansible-playbook not installed")
def test_instrumented_install_plus_realm_runs_exactly_two_ops(tmp_path: Path) -> None:
    log_file = tmp_path / "roles.log"
    roles_dir = tmp_path / "roles"
    for name in (
        "bootstrap_resolve_component",
        "install_rhbk",
        "ocp_namespace",
        "ocp_operatorgroups",
        "ocp_operator_subscription",
        "ocp_wait_operator",
        "ocp_wait_pods",
        "ocp_routes",
        "keycloak_login_events_exporter",
        "rhbk_realm",
        "rhbk_manage_federation",
        "rhbk_setup_mapper",
        "rhbk_client",
    ):
        _write_stub_role(roles_dir, name, log_file)

    # Minimal API pre_tasks stub for realm playbook
    playbooks_dir = tmp_path / "playbooks" / "rhbk"
    playbooks_dir.mkdir(parents=True)
    (playbooks_dir / "ado-rhbk-api-pre_tasks.yml").write_text(
        "---\n- name: stub api pre_tasks\n  ansible.builtin.debug:\n    msg: ok\n",
        encoding="utf-8",
    )

    deploy_text = _rewrite_fqcn(DEPLOY.read_text(encoding="utf-8")).replace(
        "vars_files:\n"
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/infra_config_vars.yml"\n'
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_openshift.yml"\n'
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_{{ component }}.yml"\n'
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vars_{{ component }}.yml"\n',
        "vars_files: []\n",
    )
    (playbooks_dir / "ado-deploy-and-configure-bootstrap.yml").write_text(
        deploy_text, encoding="utf-8"
    )

    realm_text = _rewrite_fqcn(REALM.read_text(encoding="utf-8")).replace(
        "vars_files:\n"
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/infra_config_vars.yml"\n'
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_openshift.yml"\n'
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_{{ component }}.yml"\n'
        '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vars_{{ component }}.yml"\n',
        "vars_files: []\n",
    )
    (playbooks_dir / "ado-manage-realm-bootstrap.yml").write_text(realm_text, encoding="utf-8")

    cfg = tmp_path / "ansible.cfg"
    cfg.write_text(
        f"[defaults]\nroles_path = {roles_dir}\nhost_key_checking = False\ninterpreter_python = auto_silent\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "ANSIBLE_CONFIG": str(cfg),
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_HOME": str(tmp_path / "ah"),
    }
    common = [
        "-e", "env=dev", "-e", "state=present",
        "-e", "keycloak_login_events_exporter_enabled=false",
        "-e", "host=https://api.example.test:6443", "-e", "token=unused",
        "-e", "verify_ssl=false", "-e", "apps_domain=apps.example.test",
        "-e", "rhbk_hostname=keycloak.apps.example.test",
        "-e", "rhbk_admin_user=admin", "-e", "rhbk_admin_password=x",
        "-e", "rhbk_realm=rhdev",
    ]
    for playbook in (
        playbooks_dir / "ado-deploy-and-configure-bootstrap.yml",
        playbooks_dir / "ado-manage-realm-bootstrap.yml",
    ):
        proc = subprocess.run(
            [ANSIBLE, str(playbook), *common],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            cwd=str(tmp_path),
        )
        assert proc.returncode == 0, f"{playbook.name}: {proc.stdout}\n{proc.stderr}"

    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert "rhbk_realm" in lines
    assert "install_rhbk" in lines or "install_rhbk.guard_and_resolve_db_credentials" in lines
    for forbidden in ("rhbk_manage_federation", "rhbk_setup_mapper", "rhbk_client"):
        assert forbidden not in lines, f"Install+Realm ran {forbidden}: {lines}"


def test_overlay_federation_requires_explicit_option(tmp_path: Path) -> None:
    """Populated federation_* fields must not authorize ldap_config merge."""
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    (env_dir / "vault_rhbk.yml").write_text("ldap_config: {}\n", encoding="utf-8")
    (env_dir / "vars_rhbk.yml").write_text("{}\n", encoding="utf-8")
    preflight = {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": ["rhbk"]},
        "component_options": {"rhbk": ["install", "realm"]},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {
            "rhbk": {
                "hostname": "keycloak.apps.example.test",
                "admin_password": "Chosen-admin-1",
                "realm": "rhdev",
                "federation_ldap_url": "ldap://stale.example.lab",
                "federation_bind_dn": "cn=Directory Manager",
                "federation_users_dn": "cn=users,dc=lab",
                "federation_bind_password": "should-not-apply",
            }
        },
    }
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    result = subprocess.run(
        ["python3", str(OVERLAY)],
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
    ldap = vault.get("ldap_config") or {}
    assert not ldap.get("connectionUrl"), ldap
    assert not ldap.get("bindCredential"), ldap


def test_overlay_explicit_empty_options_authorizes_no_operations(tmp_path: Path) -> None:
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    (env_dir / "vault_rhbk.yml").write_text("{}\n", encoding="utf-8")
    (env_dir / "vars_rhbk.yml").write_text("{}\n", encoding="utf-8")
    preflight = {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": ["rhbk"]},
        "component_options": {"rhbk": []},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {
            "rhbk": {
                "hostname": "keycloak.apps.example.test",
                "admin_password": "Chosen-admin-1",
            }
        },
    }
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    result = subprocess.run(
        ["python3", str(OVERLAY)],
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
    assert result.returncode == 0, result.stderr
    vars_data = yaml.safe_load((env_dir / "vars_rhbk.yml").read_text(encoding="utf-8"))
    assert vars_data.get("rhbk_selected_options") == []


def test_overlay_login_exporter_defaults_false_and_clears_stale_true(tmp_path: Path) -> None:
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    (env_dir / "vault_rhbk.yml").write_text("{}\n", encoding="utf-8")
    (env_dir / "vars_rhbk.yml").write_text(
        "keycloak_login_events_exporter_enabled: true\n",
        encoding="utf-8",
    )
    preflight = {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": ["rhbk"]},
        "component_options": {"rhbk": ["install"]},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {
            "rhbk": {
                "hostname": "keycloak.apps.example.test",
                "admin_password": "Chosen-admin-1",
                # flag absent → must become false
            }
        },
    }
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    result = subprocess.run(
        ["python3", str(OVERLAY)],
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
    assert result.returncode == 0, result.stderr
    vars_data = yaml.safe_load((env_dir / "vars_rhbk.yml").read_text(encoding="utf-8"))
    assert vars_data.get("keycloak_login_events_exporter_enabled") is False


def test_overlay_preserves_existing_vault_ldap_when_federation_unselected(
    tmp_path: Path,
) -> None:
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    (env_dir / "vault_rhbk.yml").write_text(
        yaml.safe_dump(
            {
                "ldap_config": {
                    "connectionUrl": "ldap://existing.lab",
                    "bindDn": "cn=bind",
                    "bindCredential": "keep-me",
                    "usersDn": "cn=users,dc=lab",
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
        "component_options": {"rhbk": ["install"]},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {
            "rhbk": {
                "hostname": "keycloak.apps.example.test",
                "admin_password": "Chosen-admin-1",
                "realm": "rhdev",
                "federation_ldap_url": "ldap://should-not-overwrite.lab",
            }
        },
    }
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    result = subprocess.run(
        ["python3", str(OVERLAY)],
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
    assert result.returncode == 0, result.stderr
    vault = yaml.safe_load((env_dir / "vault_rhbk.yml").read_text(encoding="utf-8"))
    ldap = vault["ldap_config"]
    assert ldap["connectionUrl"] == "ldap://existing.lab"
    assert ldap["bindCredential"] == "keep-me"
