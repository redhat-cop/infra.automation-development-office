"""Generate and reconcile managed job template execution environments.

Runs real bootstrap generation against the local collection source and a mock
Controller for apply-time EE verification. No live AAP, Hub, or Git.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
ANSIBLE = shutil.which("ansible-playbook") or str(
    Path.home() / ".local" / "bin" / "ansible-playbook"
)
HAVE_ANSIBLE = Path(ANSIBLE).exists()
TASKS = ROOT / "roles/bootstrap_controller/tasks"
PLAYBOOK = ROOT / "tests/unit/bootstrap/playbooks/assert_and_verify_jt_ee.yml"

pytestmark = pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")


def _preflight(**aap_extra) -> dict:
    aap = {
        "enabled": True,
        "hostname": "https://aap.example.test",
        "version": "26",
        "organization": "DEV",
        "inventory": "DEV-inventory",
        "project": "DEV-project",
        "git_url": "https://git.example.test/lab/bootstrap.git",
        "git_branch": "main",
        "execution_environment": "ado-ee",
        "vault_credential_name": "DEV-vault",
        "oauth_token": "SYNTHETIC-oauth",
        "admin_username": "admin",
        "admin_password": "SYNTHETIC-aap-admin",
        "vault_password": "SYNTHETIC-vault",
        "hub_push_ee": False,
    }
    aap.update(aap_extra)
    return {
        "scm_tool": "gitlab",
        "environment": "ee_test",
        "domain": "example.test",
        "components": ["openshift"],
        "component_apps": {
            "openshift": ["rhbk"],
            "rhel": [],
            "patching": [],
            "aws": [],
            "provision": [],
            "satellite": [],
        },
        "component_options": {"openshift": [], "rhbk": ["install"]},
        "aap": aap,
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
            "rhbk": {
                "hostname": "keycloak.apps.example.test",
                "admin_user": "admin",
                "admin_password": "SYNTHETIC-rhbk-admin",
                "realm": "rhdev",
                "login_events_exporter_enabled": False,
            }
        },
    }


def _collections_env(work: Path) -> dict:
    coll_root = work / "collections" / "ansible_collections" / "infra"
    coll_root.mkdir(parents=True, exist_ok=True)
    target = coll_root / "automation_development_office"
    if not target.exists():
        target.symlink_to(ROOT)
    env = os.environ.copy()
    env["HOME"] = str(work)
    env["XDG_CACHE_HOME"] = str(work / "xdg-cache")
    env["ANSIBLE_LOCAL_TMP"] = str(work / "ansible-tmp")
    env["ANSIBLE_REMOTE_TMP"] = str(work / "ansible-tmp")
    env["ANSIBLE_COLLECTIONS_PATH"] = os.pathsep.join(
        [
            str(work / "collections"),
            str(ROOT / ".ansible" / "collections"),
        ]
    )
    env["ANSIBLE_ROLES_PATH"] = ""
    env["ANSIBLE_LOCALHOST_WARNING"] = "False"
    env["ANSIBLE_FORCE_COLOR"] = "0"
    env["ANSIBLE_HOST_KEY_CHECKING"] = "False"
    env["PYTHONUSERBASE"] = str(work / "py-user")
    return env


def _run_generate(work: Path, preflight: dict, *, hub_only: bool = False) -> subprocess.CompletedProcess:
    repo = work / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    env_name = str(preflight.get("environment") or "ee_test")
    preflight_path = repo / f"ado-preflight-{env_name}.json"
    preflight_path.write_text(json.dumps(preflight, indent=2), encoding="utf-8")
    playbook = repo / "run-ado-scaffolding.yml"
    hub_flag = "true" if hub_only else "false"
    playbook.write_text(
        textwrap.dedent(
            f"""\
            ---
            - name: Generate Bootstrap Repo (EE selection test)
              hosts: localhost
              connection: local
              gather_facts: false
              vars:
                env: "{env_name}"
                generate_env_vars: true
                generate_env_vars_force: true
                bootstrap_generate_env_vars_force: true
                generate_env_vars_use_aap: true
                bootstrap_generate_env_vars_use_aap: true
                generate_playbooks: true
                generate_aap_configs: true
                apply_aap_configs: false
                bootstrap_apply_aap_configs: false
                generate_env_vars_encrypt_vault_files: false
                bootstrap_generate_env_vars_encrypt_vault_files: false
                generate_playbook_repo_git_push: false
                generate_playbook_repo_git_commit: false
                bootstrap_generate_playbook_repo_git_mode: manual
                bootstrap_hub_update_collection_only: {hub_flag}
                bootstrap_controller_generate_aap_configs_force_job_workflows: false
              roles:
                - role: infra.automation_development_office.bootstrap_controller
            """
        ),
        encoding="utf-8",
    )
    (repo / "inventory").write_text("localhost ansible_connection=local\n", encoding="utf-8")
    (repo / "ansible.cfg").write_text(
        "[defaults]\nhost_key_checking = False\nretry_files_enabled = False\n"
        "interpreter_python = auto_silent\n",
        encoding="utf-8",
    )
    return subprocess.run(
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
            "generate_aap_configs=false" if hub_only else "generate_aap_configs=true",
            "-e",
            "bootstrap_hub_update_collection_only=true" if hub_only else "bootstrap_hub_update_collection_only=false",
            "-e",
            "apply_aap_configs=false",
            "-e",
            "bootstrap_apply_aap_configs=false",
            "-e",
            "generate_env_vars_encrypt_vault_files=false",
        ],
        capture_output=True,
        text=True,
        env=_collections_env(work),
        cwd=str(repo),
        check=False,
    )


def _jt_files(repo: Path) -> list[Path]:
    jt_dir = repo / "configs" / "job_templates"
    if not jt_dir.is_dir():
        return []
    return sorted(jt_dir.glob("*.jt.yml"))


def _jt_ees(path: Path) -> list[str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [
        str(item.get("execution_environment") or "")
        for item in (data.get("controller_templates") or [])
    ]


def test_preflight_generate_stamps_selected_ee_and_does_not_create_it() -> None:
    with tempfile.TemporaryDirectory(prefix="ado-ee-gen-") as tmp:
        work = Path(tmp)
        proc = _run_generate(work, _preflight(execution_environment="ado-ee"))
        assert proc.returncode == 0, proc.stdout[-6000:] + proc.stderr[-3000:]
        repo = work / "repo"
        vars_text = (
            repo / "group_vars" / "all" / "ee_test" / "aap_config_vars.yml"
        ).read_text(encoding="utf-8")
        assert 'controller_bootstrap_execution_environment_name: "ado-ee"' in vars_text
        assert "controller_bootstrap_controller_execution_environments: []" in vars_text
        files = _jt_files(repo)
        assert files, "expected managed RHBK job templates"
        for path in files:
            assert _jt_ees(path) == ["ado-ee"] * len(_jt_ees(path))


def test_explicit_supported_ee_and_overwrite_disabled_reconcile() -> None:
    with tempfile.TemporaryDirectory(prefix="ado-ee-recon-") as tmp:
        work = Path(tmp)
        first = _run_generate(
            work, _preflight(execution_environment="ee-supported-rhel9")
        )
        assert first.returncode == 0, first.stdout[-6000:] + first.stderr[-3000:]
        repo = work / "repo"
        target = next(path for path in _jt_files(repo) if "rhbk" in path.name)
        data = yaml.safe_load(target.read_text(encoding="utf-8"))
        data["controller_templates"][0]["execution_environment"] = "stale-ee"
        data["controller_templates"][0]["description"] = "operator-kept description"
        target.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

        second = _run_generate(work, _preflight(execution_environment="ado-ee"))
        assert second.returncode == 0, second.stdout[-6000:] + second.stderr[-3000:]
        updated = yaml.safe_load(target.read_text(encoding="utf-8"))
        assert updated["controller_templates"][0]["execution_environment"] == "ado-ee"
        assert (
            updated["controller_templates"][0]["description"]
            == "operator-kept description"
        )


def test_ado_org_ado_ee_generate() -> None:
    with tempfile.TemporaryDirectory(prefix="ado-ee-ado-") as tmp:
        work = Path(tmp)
        preflight = _preflight(execution_environment="ADO-ee")
        preflight["aap"]["organization"] = "ADO"
        preflight["aap"]["inventory"] = "ADO-inventory"
        preflight["aap"]["project"] = "ADO-project"
        proc = _run_generate(work, preflight)
        assert proc.returncode == 0, proc.stdout[-6000:] + proc.stderr[-3000:]
        repo = work / "repo"
        vars_text = (
            repo / "group_vars" / "all" / "ee_test" / "aap_config_vars.yml"
        ).read_text(encoding="utf-8")
        assert 'controller_bootstrap_execution_environment_name: "ADO-ee"' in vars_text
        files = _jt_files(repo)
        assert files, "expected managed RHBK job templates"
        for path in files:
            ees = _jt_ees(path)
            assert ees and all(name == "ADO-ee" for name in ees)


def test_hub_push_keeps_selected_job_template_ee() -> None:
    with tempfile.TemporaryDirectory(prefix="ado-ee-hubpush-") as tmp:
        work = Path(tmp)
        proc = _run_generate(
            work,
            _preflight(
                execution_environment="ado-ee",
                hub_push_ee=True,
                hub_ee_name="ado-ee",
                hub_ee_execution_environment_name="DEV-ee",
            ),
        )
        assert proc.returncode == 0, proc.stdout[-6000:] + proc.stderr[-3000:]
        repo = work / "repo"
        vars_text = (
            repo / "group_vars" / "all" / "ee_test" / "aap_config_vars.yml"
        ).read_text(encoding="utf-8")
        assert 'controller_bootstrap_execution_environment_name: "ado-ee"' in vars_text
        assert 'bootstrap_controller_hub_ee_name: "ado-ee"' in vars_text
        assert (
            'bootstrap_controller_hub_ee_execution_environment_name: "DEV-ee"'
            in vars_text
        )
        assert "controller_bootstrap_controller_execution_environments: []" in vars_text
        files = _jt_files(repo)
        assert files
        for path in files:
            ees = _jt_ees(path)
            assert ees and all(name == "ado-ee" for name in ees)


def test_blank_preflight_ee_fails_generate() -> None:
    with tempfile.TemporaryDirectory(prefix="ado-ee-blank-") as tmp:
        work = Path(tmp)
        proc = _run_generate(work, _preflight(execution_environment=""))
        assert proc.returncode != 0
        combined = proc.stdout + proc.stderr
        assert "Execution Environment is empty" in combined
        assert "ee-supported-rhel9" not in (
            (work / "repo" / "group_vars" / "all" / "ee_test" / "aap_config_vars.yml")
            .read_text(encoding="utf-8")
            if (
                work / "repo" / "group_vars" / "all" / "ee_test" / "aap_config_vars.yml"
            ).is_file()
            else ""
        )


def test_hub_only_does_not_rewrite_unrelated_job_templates() -> None:
    with tempfile.TemporaryDirectory(prefix="ado-ee-hub-") as tmp:
        work = Path(tmp)
        first = _run_generate(work, _preflight(execution_environment="ado-ee"))
        assert first.returncode == 0, first.stdout[-6000:] + first.stderr[-3000:]
        repo = work / "repo"
        target = next(path for path in _jt_files(repo) if "rhbk" in path.name)
        original = target.read_text(encoding="utf-8")
        data = yaml.safe_load(original)
        data["controller_templates"][0]["execution_environment"] = "stale-ee"
        stale = yaml.safe_dump(data, sort_keys=False)
        target.write_text(stale, encoding="utf-8")

        hub = _run_generate(
            work,
            _preflight(
                execution_environment="ee-supported-rhel9",
                hub_update_collection_only=True,
                standalone_run=True,
            ),
            hub_only=True,
        )
        combined = hub.stdout + hub.stderr
        generate_at = combined.find("Generate AAP config files")
        assert generate_at >= 0, combined[-4000:]
        assert "skipping: [localhost]" in combined[generate_at:generate_at + 120]
        # Hub-only still contacts Controller for the collection update. The
        # isolation requirement is that unrelated job-template YAML is untouched.
        assert target.read_text(encoding="utf-8") == stale


class _MockJtState:
    def __init__(self, ee_name: str) -> None:
        self.ee_name = ee_name
        self.templates = {
            "DEV | Deploy RHBK": {
                "id": 67,
                "name": "DEV | Deploy RHBK",
                "summary_fields": {
                    "execution_environment": {"id": 5, "name": ee_name}
                },
            }
        }


def _start_mock(state: _MockJtState) -> tuple[HTTPServer, int]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            if parsed.path.rstrip("/").endswith("job_templates"):
                name = (qs.get("name") or [""])[0]
                results = [
                    row
                    for row in state.templates.values()
                    if not name or row["name"] == name
                ]
                body = json.dumps({"count": len(results), "results": results}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def _run_assert_verify(jt_file: Path, selected: str, controller_ee: str, verify: bool):
    state = _MockJtState(controller_ee)
    server, port = _start_mock(state)
    try:
        with tempfile.TemporaryDirectory(prefix="ado-ee-verify-") as tmp:
            work = Path(tmp)
            env = _collections_env(work)
            env["ADO_MOCK_CONTROLLER_URL"] = f"http://127.0.0.1:{port}"
            env["ADO_TEST_SELECTED_EE"] = selected
            env["ADO_TEST_JT_FILE"] = str(jt_file)
            env["ADO_BOOTSTRAP_CONTROLLER_TASKS"] = str(TASKS)
            env["ADO_TEST_VERIFY_CONTROLLER"] = "1" if verify else "0"
            return subprocess.run(
                [ANSIBLE, str(PLAYBOOK), "-i", "localhost,", "-c", "local"],
                capture_output=True,
                text=True,
                env=env,
                cwd=str(ROOT),
                check=False,
            )
    finally:
        server.shutdown()


def test_apply_fails_when_generated_yaml_ee_differs() -> None:
    with tempfile.TemporaryDirectory(prefix="ado-ee-yaml-") as tmp:
        jt = Path(tmp) / "ado-rhbk.jt.yml"
        jt.write_text(
            yaml.safe_dump(
                {
                    "controller_templates": [
                        {
                            "name": "DEV | Deploy RHBK",
                            "execution_environment": "ee-supported-rhel9",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        proc = _run_assert_verify(jt, "ado-ee", "ado-ee", verify=False)
        assert proc.returncode != 0
        assert "ado-ee" in (proc.stdout + proc.stderr)
        assert "DEV | Deploy RHBK" in (proc.stdout + proc.stderr)


def test_apply_verifies_controller_job_template_ee() -> None:
    with tempfile.TemporaryDirectory(prefix="ado-ee-ok-") as tmp:
        jt = Path(tmp) / "ado-rhbk.jt.yml"
        jt.write_text(
            yaml.safe_dump(
                {
                    "controller_templates": [
                        {
                            "name": "DEV | Deploy RHBK",
                            "execution_environment": "ado-ee",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        ok = _run_assert_verify(jt, "ado-ee", "ado-ee", verify=True)
        assert ok.returncode == 0, ok.stdout + ok.stderr
        bad = _run_assert_verify(jt, "ado-ee", "ee-supported-rhel9", verify=True)
        assert bad.returncode != 0
        assert "ee-supported-rhel9" in (bad.stdout + bad.stderr)
