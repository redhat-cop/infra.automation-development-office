"""Generate real Grafana bootstrap repos and inspect the local execution plan.

Uses the collection source tree (no tarball build). No live AAP, OpenShift,
Git push, or Preflight container.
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
ANSIBLE = shutil.which("ansible-playbook")
ORCH = "playbooks/grafana/ado-grafana-orchestrate-bootstrap.yml"
INSTALL = "playbooks/grafana/ado-deploy-install-bootstrap.yml"
OIDC = "playbooks/grafana/ado-deploy-oidc-bootstrap.yml"
DATASOURCE = "playbooks/grafana/ado-deploy-datasource-bootstrap.yml"
DASHBOARDS = "playbooks/grafana/ado-deploy-dashboards-bootstrap.yml"
EMAIL = "playbooks/grafana/ado-deploy-email-bootstrap.yml"
LEGACY = "playbooks/grafana/ado-deploy-bootstrap.yml"

pytestmark = pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")


def _collections_path(tmp_path: Path) -> Path:
    collections = tmp_path / "collections"
    dest = collections / "ansible_collections" / "infra" / "automation_development_office"
    dest.parent.mkdir(parents=True)
    dest.symlink_to(ROOT, target_is_directory=True)
    return collections


def _preflight(*, options: list[str], using_aap: bool) -> dict:
    oidc_enabled = "oidc" in options
    return {
        "scm_tool": "gitlab",
        "environment": "gen_test",
        "domain": "example.test",
        "components": ["openshift"],
        "component_apps": {
            "openshift": ["grafana"],
            "rhel": [],
            "patching": [],
            "aws": [],
            "provision": [],
            "satellite": [],
        },
        "component_options": {"openshift": [], "grafana": options},
        "aap": {
            "enabled": using_aap,
            "hostname": "https://aap.example.test",
            "version": "26",
            "organization": "DEV",
            "inventory": "DEV-inventory",
            "project": "DEV-project",
            "git_url": "https://git.example.test/lab/bootstrap.git",
            "git_branch": "main",
            "execution_environment": "ee-supported-rhel9",
            "vault_credential_name": "ado-vault",
            "oauth_token": "SYNTHETIC-oauth",
            "admin_username": "admin",
            "admin_password": "SYNTHETIC-aap-admin",
            "vault_password": "SYNTHETIC-vault",
        },
        "openshift": {
            "api_host": "https://api.example.test:6443",
            "apps_domain": "apps.example.test",
            "token": "SYNTHETIC-ocp-token",
        },
        "git": {
            "url": "https://git.example.test/lab/bootstrap.git",
            "branch": "main",
            "token": "SYNTHETIC-git-token",
        },
        "component_config": {
            "grafana": {
                "hostname": "grafana.apps.example.test",
                "admin_password": "SYNTHETIC-grafana-admin",
                "oidc": {
                    "enabled": oidc_enabled,
                    "mode": "manual",
                    "issuer": "https://keycloak.example.test/realms/rhdev",
                    "client_id": "grafana",
                    "client_secret": "SYNTHETIC-grafana-oidc",
                },
            }
        },
    }


def _run_generate(collections_path: Path, work: Path, preflight: dict) -> Path:
    using_aap = bool((preflight.get("aap") or {}).get("enabled"))
    gen_aap = "true" if using_aap else "false"
    repo = work / "repo"
    repo.mkdir(parents=True)
    preflight_path = repo / "ado-preflight-gen_test.json"
    preflight_path.write_text(json.dumps(preflight, indent=2), encoding="utf-8")
    playbook = repo / "run-ado-scaffolding.yml"
    playbook.write_text(
        textwrap.dedent(
            f"""\
            ---
            - name: Generate Grafana playbooks (unit — no apply / no git push)
              hosts: localhost
              connection: local
              gather_facts: false
              vars:
                env: gen_test
                generate_env_vars: true
                generate_env_vars_force: true
                bootstrap_generate_env_vars_force: true
                generate_env_vars_use_aap: {gen_aap}
                bootstrap_generate_env_vars_use_aap: {gen_aap}
                generate_playbooks: true
                generate_aap_configs: {gen_aap}
                apply_aap_configs: false
                bootstrap_apply_aap_configs: false
                generate_env_vars_encrypt_vault_files: false
                bootstrap_generate_env_vars_encrypt_vault_files: false
                generate_playbook_repo_git_push: false
                generate_playbook_repo_git_commit: false
                bootstrap_generate_playbook_repo_git_mode: manual
              roles:
                - role: infra.automation_development_office.bootstrap_controller
            """
        ),
        encoding="utf-8",
    )
    (repo / "inventory").write_text(
        "localhost ansible_connection=local\n", encoding="utf-8"
    )
    (repo / "ansible.cfg").write_text(
        "[defaults]\nhost_key_checking = False\nretry_files_enabled = False\n"
        "interpreter_python = auto_silent\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            ANSIBLE,
            str(playbook),
            "-i",
            str(repo / "inventory"),
            "-e",
            "env=gen_test",
            "-e",
            f"preflight_json={preflight_path}",
            "-e",
            f"generate_aap_configs={gen_aap}",
            "-e",
            f"generate_env_vars_use_aap={gen_aap}",
            "-e",
            "apply_aap_configs=false",
            "-e",
            "bootstrap_apply_aap_configs=false",
            "-e",
            "generate_env_vars_encrypt_vault_files=false",
            "-e",
            "bootstrap_generate_env_vars_encrypt_vault_files=false",
        ],
        capture_output=True,
        text=True,
        env={
            **{
                key: value
                for key, value in os.environ.items()
                if key
                not in (
                    "ANSIBLE_VAULT_PASSWORD_FILE",
                    "ANSIBLE_VAULT_IDENTITY_LIST",
                )
            },
            "ANSIBLE_COLLECTIONS_PATH": os.pathsep.join(
                [
                    str(collections_path),
                    str(Path.home() / ".ansible" / "collections"),
                    "/usr/share/ansible/collections",
                ]
            ),
            "ANSIBLE_CONFIG": str(repo / "ansible.cfg"),
            "ANSIBLE_ROLES_PATH": "",
            "ANSIBLE_LOCALHOST_WARNING": "False",
            "ANSIBLE_FORCE_COLOR": "0",
            "ANSIBLE_HOME": str(work / "ansible_home"),
        },
        cwd=str(repo),
        check=False,
    )
    assert proc.returncode == 0, proc.stdout[-8000:] + proc.stderr[-4000:]
    return repo


def _plan_playbooks(repo: Path) -> list[str]:
    plan = json.loads((repo / "component-run-plan.json").read_text(encoding="utf-8"))
    return [str(step.get("playbook") or "") for step in plan.get("steps") or []]


def _assert_parent_and_parse_deps(repo: Path) -> None:
    orch = repo / ORCH
    assert orch.is_file(), "generated repo missing Grafana orchestrator"
    text = orch.read_text(encoding="utf-8")
    assert "ansible.builtin.import_playbook:" in text
    for child in (
        INSTALL,
        OIDC,
        DATASOURCE,
        DASHBOARDS,
        EMAIL,
        "playbooks/grafana/ado-deploy-folders-bootstrap.yml",
        "playbooks/grafana/ado-deploy-alerts-bootstrap.yml",
        "playbooks/grafana/ado-create-custom-route.yml",
        "playbooks/grafana/ado-install-grafana-standalone-bootstrap.yml",
    ):
        assert (repo / child).is_file(), f"parse dependency missing on disk: {child}"
    runner = (repo / "local_components.py").read_text(encoding="utf-8")
    assert "ado-grafana-orchestrate" in runner
    assert "ansible.builtin.import_playbook" in runner


@pytest.mark.parametrize(
    ("name", "options", "authorized"),
    [
        ("install_only", ["install"], [INSTALL]),
        (
            "live_all_selected",
            ["install", "dashboards", "datasources", "oidc"],
            [INSTALL, DASHBOARDS, DATASOURCE, OIDC],
        ),
        ("datasource_only", ["datasources"], [DATASOURCE]),
        ("dashboard_only", ["dashboards"], [DASHBOARDS]),
        ("oidc_only", ["oidc"], [OIDC]),
    ],
)
def test_without_aap_generation_includes_orchestrator(
    tmp_path: Path, name: str, options: list[str], authorized: list[str]
) -> None:
    collections = _collections_path(tmp_path / f"cols-{name}")
    repo = _run_generate(
        collections, tmp_path / name, _preflight(options=options, using_aap=False)
    )
    _assert_parent_and_parse_deps(repo)
    plan = _plan_playbooks(repo)
    assert plan.count(ORCH) == 1, plan
    assert LEGACY not in plan, f"{name}: legacy Grafana playbook leaked into Preflight plan"
    for path in authorized:
        assert path in plan, f"{name}: authorized child missing from plan: {path} in {plan}"
    for path in (INSTALL, OIDC, DATASOURCE, DASHBOARDS, EMAIL):
        if path not in authorized:
            assert path not in plan, (
                f"{name}: unselected child leaked into plan: {path} in {plan}"
            )
    plan_doc = json.loads((repo / "component-run-plan.json").read_text(encoding="utf-8"))
    blob = " ".join(
        f"{step.get('title', '')} {step.get('reason', '')}"
        for step in plan_doc.get("steps") or []
    )
    assert "legacy" not in blob.lower()
    assert "orchestrat" not in blob.lower()
    persist = (
        ROOT / "roles/grafana_install/tasks/ensure-grafana-persistence.yml"
    ).read_text(encoding="utf-8")
    install_pb = (repo / INSTALL).read_text(encoding="utf-8")
    assert "grafana_install" in install_pb
    assert "migrate-grafana-emptydir.yml" not in persist
    assert "already mounts" in persist
    assert "Existing PVC contents are preserved" in persist
    assert "Preserve an existing emptyDir Grafana instance" in persist
    assert "would hide that database" not in persist
    vars_path = repo / "group_vars" / "all" / "gen_test" / "vars_grafana.yml"
    selected = yaml.safe_load(vars_path.read_text(encoding="utf-8")).get(
        "grafana_selected_options"
    )
    assert selected == options


def test_using_aap_generation_keeps_child_job_templates(tmp_path: Path) -> None:
    collections = _collections_path(tmp_path / "cols-aap")
    options = ["install", "dashboards", "datasources", "oidc"]
    repo = _run_generate(
        collections,
        tmp_path / "using-aap",
        _preflight(options=options, using_aap=True),
    )
    _assert_parent_and_parse_deps(repo)
    plan = _plan_playbooks(repo)
    assert ORCH in plan
    assert LEGACY not in plan
    install_pb = (repo / INSTALL).read_text(encoding="utf-8")
    assert "grafana_install" in install_pb
    persist = (
        ROOT / "roles/grafana_install/tasks/ensure-grafana-persistence.yml"
    ).read_text(encoding="utf-8")
    assert "migrate-grafana-emptydir.yml" not in persist
    assert "Preserve an existing emptyDir Grafana instance" in persist
    jt_dir = repo / "configs" / "job_templates"
    assert jt_dir.is_dir()
    jt_names = {path.name for path in jt_dir.glob("*grafana*")}
    assert any("deploy-bootstrap" in name or "grafana-deploy" in name for name in jt_names)
    assert any("oidc" in name for name in jt_names)
    assert any("datasource" in name for name in jt_names)
    assert any("dashboard" in name for name in jt_names)
    assert not any("orchestrate" in name for name in jt_names)
    wf_dir = repo / "configs" / "workflows"
    assert wf_dir.is_dir()
    assert list(wf_dir.glob("*grafana*")), "Using AAP must keep Grafana workflow seeds"
