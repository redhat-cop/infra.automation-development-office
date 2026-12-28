"""ACS playbook waits for the operator before creating Central.

Checks the seed playbook and a generated bootstrap repo for both
Using AAP and Without AAP. Generation uses the local collection source;
it does not publish or install a packaged tarball.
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
SEED = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/acs"
    / "ado-deploy-and-configure-bootstrap.yml"
)
ANSIBLE = shutil.which("ansible-playbook")


def _role_names(playbook_text: str) -> list[str]:
    docs = yaml.safe_load(playbook_text)
    play = docs[0]
    names = []
    for item in play.get("roles") or []:
        if isinstance(item, str):
            names.append(item)
        else:
            names.append(item.get("role"))
    return names


def _assert_acs_sequence(playbook_text: str, label: str) -> None:
    names = _role_names(playbook_text)
    assert "infra.automation_development_office.ocp_operator_subscription" in names, label
    assert "infra.automation_development_office.ocp_wait_operator" in names, label
    assert "infra.automation_development_office.ocp_acs" in names, label
    sub = names.index("infra.automation_development_office.ocp_operator_subscription")
    wait = names.index("infra.automation_development_office.ocp_wait_operator")
    acs = names.index("infra.automation_development_office.ocp_acs")
    assert sub < wait < acs, f"{label} role order {names}"
    assert "operator_namespace" in playbook_text
    assert "operator_subscription_namespace" in playbook_text
    assert "operator_name" in playbook_text
    assert "rhacs-operator" in playbook_text


def test_seed_playbook_waits_for_operator_before_central() -> None:
    _assert_acs_sequence(SEED.read_text(), "seed")


def _preflight(*, using_aap: bool) -> dict:
    return {
        "scm_tool": "gitlab",
        "environment": "acs_seq",
        "domain": "example.test",
        "components": ["openshift"],
        "component_apps": {"openshift": ["acs"], "rhel": [], "patching": [], "aws": [], "provision": [], "satellite": []},
        "component_options": {"openshift": []},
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
            "acs": {
                "hostname": "central.apps.example.test",
                "admin_password": "SYNTHETIC-acs-admin",
                "namespace": "stackrox",
                "storage": "example-storage",
            }
        },
    }


def _collections_path(work: Path) -> Path:
    coll = work / "collections" / "ansible_collections" / "infra"
    coll.mkdir(parents=True)
    target = coll / "automation_development_office"
    target.symlink_to(ROOT, target_is_directory=True)
    extra = Path.home() / ".ansible" / "collections"
    return Path(str(work / "collections") + os.pathsep + str(extra))


def _run_generate(work: Path, preflight: dict) -> Path:
    collections_path = _collections_path(work)
    repo = work / "repo"
    repo.mkdir()
    env_name = preflight["environment"]
    using_aap = bool(preflight["aap"]["enabled"])
    gen_aap = "true" if using_aap else "false"
    preflight_path = repo / f"ado-preflight-{env_name}.json"
    preflight_path.write_text(json.dumps(preflight, indent=2), encoding="utf-8")
    playbook = repo / "run-ado-scaffolding.yml"
    playbook.write_text(
        textwrap.dedent(
            f"""\
            ---
            - name: Generate Bootstrap Repo (ACS sequencing — no apply / no git push)
              hosts: localhost
              connection: local
              gather_facts: false
              vars:
                env: "{env_name}"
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
    (repo / "inventory").write_text("localhost ansible_connection=local\n", encoding="utf-8")
    local_tmp = work / "ansible-tmp"
    remote_tmp = work / "ansible-remote-tmp"
    local_tmp.mkdir(parents=True, exist_ok=True)
    remote_tmp.mkdir(parents=True, exist_ok=True)
    (repo / "ansible.cfg").write_text(
        "[defaults]\n"
        "host_key_checking = False\n"
        "retry_files_enabled = False\n"
        "interpreter_python = auto_silent\n"
        f"local_tmp = {local_tmp}\n"
        f"remote_tmp = {remote_tmp}\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "ANSIBLE_COLLECTIONS_PATH": str(collections_path),
        "ANSIBLE_ROLES_PATH": "",
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_FORCE_COLOR": "0",
        "ANSIBLE_HOME": str(work / "ansible_home"),
        "ANSIBLE_LOCAL_TEMP": str(local_tmp),
        "ANSIBLE_REMOTE_TEMP": str(remote_tmp),
        "ANSIBLE_CONFIG": str(repo / "ansible.cfg"),
    }
    Path(env["ANSIBLE_LOCAL_TEMP"]).mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            ANSIBLE,
            str(playbook),
            "-i",
            str(repo / "inventory"),
            "-e",
            f"env={env_name}",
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
        env=env,
        cwd=str(repo),
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(proc.stdout[-8000:] + proc.stderr[-4000:])
    generated = repo / "playbooks" / "acs" / "ado-deploy-and-configure-bootstrap.yml"
    assert generated.is_file(), f"generated ACS playbook missing in {repo}"
    return generated


@pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")
@pytest.mark.parametrize("using_aap", [False, True])
def test_generated_playbook_waits_for_operator(tmp_path: Path, using_aap: bool) -> None:
    home_tmp = Path.home() / ".cache" / "ado-acs-generate-tests"
    home_tmp.mkdir(parents=True, exist_ok=True)
    work = tmp_path
    if str(work).startswith("/tmp/"):
        work = home_tmp / tmp_path.name
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
    generated = _run_generate(work, _preflight(using_aap=using_aap))
    label = "Using AAP" if using_aap else "Without AAP"
    _assert_acs_sequence(generated.read_text(), label)
    if using_aap:
        playbooks = list((work / "repo").rglob("*.yml"))
        joined = "\n".join(p.read_text(errors="ignore") for p in playbooks)
        assert "playbooks/acs/ado-deploy-and-configure-bootstrap.yml" in joined
