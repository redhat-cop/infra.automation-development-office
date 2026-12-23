"""Grafana Install vs Day-2 execution-scope integrity."""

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
PLAYBOOKS = ROOT / "roles/bootstrap_generate_playbook_repo/files/playbooks/grafana"
ORCHESTRATE = PLAYBOOKS / "ado-grafana-orchestrate-bootstrap.yml"
INSTALL = PLAYBOOKS / "ado-deploy-install-bootstrap.yml"
OIDC = PLAYBOOKS / "ado-deploy-oidc-bootstrap.yml"
EMAIL = PLAYBOOKS / "ado-deploy-email-bootstrap.yml"
LEGACY = PLAYBOOKS / "ado-deploy-bootstrap.yml"
OVERLAY = ROOT / "roles/bootstrap_generate_env_vars/files/overlay_preflight_component_values.py"
GENERATE = ROOT / "roles/bootstrap_generate_env_vars/tasks/main.yml"
PLAYBOOK_CATALOG = ROOT / "roles/bootstrap_generate_playbook_repo/defaults/main.yml"
ANSIBLE = shutil.which("ansible-playbook") or "/usr/bin/ansible-playbook"


def test_grafana_orchestrate_is_emitted_when_grafana_is_selected() -> None:
    """Catalogue tags the parent grafana_orchestrate; generation must select it."""
    generate = GENERATE.read_text(encoding="utf-8")
    assert "['grafana_orchestrate']" in generate
    assert "bootstrap_generate_env_vars_preflight_grafana_selected" in generate
    catalog = yaml.safe_load(PLAYBOOK_CATALOG.read_text(encoding="utf-8"))
    by_dest = {
        item["dest"]: item["app"]
        for item in catalog["bootstrap_generate_playbook_repo_generated_playbooks"]
    }
    assert (
        by_dest["playbooks/grafana/ado-grafana-orchestrate-bootstrap.yml"]
        == "grafana_orchestrate"
    )


def test_orchestrator_imports_children_and_not_roles() -> None:
    text = ORCHESTRATE.read_text(encoding="utf-8")
    assert "include_role" not in text
    assert "grafana_selected_options" in text
    for child in (
        "ado-deploy-install-bootstrap.yml",
        "ado-deploy-oidc-bootstrap.yml",
        "ado-deploy-email-bootstrap.yml",
        "ado-deploy-datasource-bootstrap.yml",
        "ado-deploy-folders-bootstrap.yml",
        "ado-deploy-dashboards-bootstrap.yml",
        "ado-deploy-alerts-bootstrap.yml",
        "ado-create-custom-route.yml",
        "ado-install-grafana-standalone-bootstrap.yml",
    ):
        assert f"import_playbook: {child}" in text
    assert "import_playbook: ado-deploy-bootstrap.yml" not in text


def test_install_playbook_does_not_set_fact_scope_or_disable_oidc() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    assert "grafana_install_scope: install" in text
    assert "grafana_install_include_oidc: false" in text
    assert "combine({'enabled': false}" not in text
    data = yaml.safe_load(text)
    facts = []
    for play in data:
        for task in play.get("pre_tasks") or []:
            set_fact = task.get("ansible.builtin.set_fact") or {}
            facts.extend(set_fact.keys())
    assert "grafana_install_scope" not in facts
    assert "oidc" not in facts


def test_oidc_and_email_children_pin_configure_scope() -> None:
    assert "grafana_install_scope: oidc" in OIDC.read_text(encoding="utf-8")
    assert "grafana_install_scope: email" in EMAIL.read_text(encoding="utf-8")


def test_legacy_bootstrap_remains_full_stack_cli_entry() -> None:
    text = LEGACY.read_text(encoding="utf-8")
    assert "import_playbook: ado-deploy-install-bootstrap.yml" in text
    assert "import_playbook: ado-deploy-oidc-bootstrap.yml" in text
    assert "import_playbook: ado-create-custom-route.yml" in text


def _write_stub_role(roles_dir: Path, name: str, log_file: Path) -> None:
    role = roles_dir / name
    (role / "tasks").mkdir(parents=True)
    (role / "tasks" / "main.yml").write_text(
        textwrap.dedent(
            f"""
            ---
            - name: Record {name}
              ansible.builtin.shell: echo {name} >> {log_file}
              changed_when: true
            """
        ),
        encoding="utf-8",
    )


def _strip_vars(text: str) -> str:
    for block in (
        (
            "vars_files:\n"
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/infra_config_vars.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_openshift.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_{{ component }}.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vars_rhbk.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_rhbk.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vars_{{ component }}.yml"\n'
        ),
        (
            "vars_files:\n"
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/infra_config_vars.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_openshift.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vault_{{ component }}.yml"\n'
            '    - "{{ playbook_dir }}/../../group_vars/all/{{ env }}/vars_{{ component }}.yml"\n'
        ),
    ):
        text = text.replace(block, "vars_files: []\n")
    return text.replace(
        "infra.automation_development_office.",
        "",
    )


@pytest.mark.skipif(not Path(ANSIBLE).exists(), reason="ansible-playbook not installed")
def test_orchestrator_live_selection_runs_only_selected_children(tmp_path: Path) -> None:
    log_file = tmp_path / "roles.log"
    roles_dir = tmp_path / "roles"
    for name in (
        "bootstrap_resolve_component",
        "ocp_namespace",
        "ocp_operatorgroups",
        "ocp_operator_subscription",
        "ocp_wait_operator",
        "grafana_install",
        "ocp_wait_pods",
        "grafana_create_datasource",
        "grafana_manage_folders",
        "grafana_upload_dashboards",
        "grafana_upload_alerts",
        "ocp_component_route",
        "install_grafana_standalone",
        # Standalone child uses this role name after FQCN strip. Ansible still
        # resolves roles on skipped import_playbook children.
        "install_grafana",
    ):
        _write_stub_role(roles_dir, name, log_file)

    playbooks_dir = tmp_path / "playbooks" / "grafana"
    playbooks_dir.mkdir(parents=True)
    for src in PLAYBOOKS.glob("*.yml"):
        (playbooks_dir / src.name).write_text(
            _strip_vars(src.read_text(encoding="utf-8")),
            encoding="utf-8",
        )

    env_dir = tmp_path / "group_vars" / "all" / "dev"
    env_dir.mkdir(parents=True)
    (env_dir / "vars_grafana.yml").write_text(
        "grafana_selected_options:\n"
        "  - install\n"
        "  - dashboards\n"
        "  - datasources\n"
        "  - oidc\n",
        encoding="utf-8",
    )

    remote_tmp = tmp_path / "ansible-tmp"
    remote_tmp.mkdir(exist_ok=True)
    cfg = tmp_path / "ansible.cfg"
    cfg.write_text(
        "[defaults]\n"
        f"roles_path = {roles_dir}\n"
        "host_key_checking = False\n"
        "retry_files_enabled = False\n"
        "interpreter_python = auto_silent\n"
        f"remote_tmp = {remote_tmp}\n"
        f"local_tmp = {remote_tmp}\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            ANSIBLE,
            str(playbooks_dir / "ado-grafana-orchestrate-bootstrap.yml"),
            "-e",
            "env=dev",
            "-e",
            "state=present",
            "-e",
            "host=https://api.example.test:6443",
            "-e",
            "token=unused",
            "-e",
            "verify_ssl=false",
        ],
        capture_output=True,
        text=True,
        env={
            **{k: v for k, v in os.environ.items() if k != "ANSIBLE_VAULT_PASSWORD_FILE"},
            "ANSIBLE_CONFIG": str(cfg),
            "ANSIBLE_LOCALHOST_WARNING": "False",
            "ANSIBLE_HOME": str(tmp_path / "ah"),
        },
        check=False,
        cwd=str(tmp_path),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert lines.count("grafana_install") == 2  # install + oidc
    assert "grafana_create_datasource" in lines
    assert "grafana_upload_dashboards" in lines
    for forbidden in (
        "grafana_manage_folders",
        "grafana_upload_alerts",
        "ocp_component_route",
        "install_grafana_standalone",
    ):
        assert forbidden not in lines, f"orchestrator ran {forbidden}: {lines}"
    # Email uses grafana_install; a third grafana_install would mean SMTP ran.
    assert lines.count("grafana_install") == 2


@pytest.mark.skipif(not Path(ANSIBLE).exists(), reason="ansible-playbook not installed")
def test_orchestrator_oidc_only_does_not_install(tmp_path: Path) -> None:
    log_file = tmp_path / "roles.log"
    roles_dir = tmp_path / "roles"
    for name in (
        "bootstrap_resolve_component",
        "ocp_namespace",
        "ocp_operatorgroups",
        "ocp_operator_subscription",
        "ocp_wait_operator",
        "grafana_install",
        "ocp_wait_pods",
        "grafana_create_datasource",
        "grafana_manage_folders",
        "grafana_upload_dashboards",
        "grafana_upload_alerts",
        "ocp_component_route",
        "install_grafana_standalone",
        "install_grafana",
    ):
        _write_stub_role(roles_dir, name, log_file)

    playbooks_dir = tmp_path / "playbooks" / "grafana"
    playbooks_dir.mkdir(parents=True)
    for src in PLAYBOOKS.glob("*.yml"):
        (playbooks_dir / src.name).write_text(
            _strip_vars(src.read_text(encoding="utf-8")),
            encoding="utf-8",
        )

    env_dir = tmp_path / "group_vars" / "all" / "dev"
    env_dir.mkdir(parents=True)
    (env_dir / "vars_grafana.yml").write_text(
        "grafana_selected_options:\n  - oidc\n",
        encoding="utf-8",
    )

    remote_tmp = tmp_path / "ansible-tmp"
    remote_tmp.mkdir(exist_ok=True)
    cfg = tmp_path / "ansible.cfg"
    cfg.write_text(
        "[defaults]\n"
        f"roles_path = {roles_dir}\n"
        "host_key_checking = False\n"
        "retry_files_enabled = False\n"
        "interpreter_python = auto_silent\n"
        f"remote_tmp = {remote_tmp}\n"
        f"local_tmp = {remote_tmp}\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            ANSIBLE,
            str(playbooks_dir / "ado-grafana-orchestrate-bootstrap.yml"),
            "-e",
            "env=dev",
            "-e",
            "state=present",
            "-e",
            "host=https://api.example.test:6443",
            "-e",
            "token=unused",
            "-e",
            "verify_ssl=false",
        ],
        capture_output=True,
        text=True,
        env={
            **{k: v for k, v in os.environ.items() if k != "ANSIBLE_VAULT_PASSWORD_FILE"},
            "ANSIBLE_CONFIG": str(cfg),
            "ANSIBLE_LOCALHOST_WARNING": "False",
            "ANSIBLE_HOME": str(tmp_path / "ah"),
        },
        check=False,
        cwd=str(tmp_path),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert lines.count("grafana_install") == 1
    for forbidden in (
        "ocp_namespace",
        "ocp_operatorgroups",
        "ocp_operator_subscription",
        "grafana_create_datasource",
        "grafana_upload_dashboards",
        "grafana_manage_folders",
        "install_grafana",
        "ocp_component_route",
    ):
        assert forbidden not in lines, f"OIDC-only orchestrator ran {forbidden}: {lines}"


def test_overlay_writes_grafana_selected_options(tmp_path: Path) -> None:
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    (env_dir / "vault_grafana.yml").write_text("{}\n", encoding="utf-8")
    (env_dir / "vars_grafana.yml").write_text("{}\n", encoding="utf-8")
    preflight = {
        "environment": "t",
        "components": ["openshift"],
        "component_apps": {"openshift": ["grafana"]},
        "component_options": {"grafana": ["install", "datasources", "dashboards"]},
        "openshift": {"apps_domain": "apps.example.test"},
        "component_config": {
            "grafana": {
                "hostname": "grafana.apps.example.test",
                "admin_password": "Chosen-admin-1",
                "oidc": {"enabled": False},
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
            "ADO_SELECTED_COMPONENTS": '["grafana"]',
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    vars_data = yaml.safe_load((env_dir / "vars_grafana.yml").read_text(encoding="utf-8"))
    assert vars_data.get("grafana_selected_options") == [
        "install",
        "datasources",
        "dashboards",
    ]
