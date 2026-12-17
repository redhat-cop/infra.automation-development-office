"""Real bootstrap generation against the collection (no live AAP/OCP/Git).

This is the acceptance layer that unit/Playwright/buildable checks do not cover:
Ansible must evaluate every Jinja expression in bootstrap_generate_env_vars and
produce a generated repository with the expected playbooks and vars.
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
GALAXY = shutil.which("ansible-galaxy")

pytestmark = [
    pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed"),
    pytest.mark.skipif(not GALAXY, reason="ansible-galaxy not installed"),
]


def _base_preflight(**overrides) -> dict:
    data = {
        "scm_tool": "gitlab",
        "environment": "gen_test",
        "domain": "example.test",
        "components": ["openshift"],
        "component_apps": {
            "openshift": [],
            "rhel": [],
            "patching": [],
            "aws": [],
            "provision": [],
            "satellite": [],
        },
        "component_options": {
            "openshift": [],
        },
        "aap": {
            "enabled": False,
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
        "component_config": {},
    }
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            merged = dict(data[key])
            merged.update(value)
            data[key] = merged
        else:
            data[key] = value
    return data


def _rhbk_cfg(**extra) -> dict:
    cfg = {
        "hostname": "keycloak.apps.example.test",
        "admin_user": "admin",
        "admin_password": "SYNTHETIC-rhbk-admin",
        "realm": "rhdev",
        "login_events_exporter_enabled": False,
    }
    cfg.update(extra)
    return cfg


SCENARIOS = {
    "rhbk_install_realm_without_aap": _base_preflight(
        component_apps={"openshift": ["rhbk"]},
        component_options={"openshift": [], "rhbk": ["install", "realm"]},
        aap={"enabled": False},
        component_config={"rhbk": _rhbk_cfg()},
    ),
    "rhbk_install_only_without_aap": _base_preflight(
        component_apps={"openshift": ["rhbk"]},
        component_options={"openshift": [], "rhbk": ["install"]},
        aap={"enabled": False},
        component_config={"rhbk": _rhbk_cfg()},
    ),
    "rhbk_realm_only_without_aap": _base_preflight(
        component_apps={"openshift": ["rhbk"]},
        component_options={"openshift": [], "rhbk": ["realm"]},
        aap={"enabled": False},
        component_config={"rhbk": _rhbk_cfg()},
    ),
    "rhbk_explicit_empty_without_aap": _base_preflight(
        component_apps={"openshift": ["rhbk"]},
        component_options={"openshift": [], "rhbk": []},
        aap={"enabled": False},
        component_config={"rhbk": _rhbk_cfg()},
    ),
    "rhbk_legacy_missing_without_aap": _base_preflight(
        component_apps={"openshift": ["rhbk"]},
        component_options={"openshift": []},
        aap={"enabled": False},
        component_config={"rhbk": _rhbk_cfg()},
    ),
    "rhbk_install_realm_using_aap": _base_preflight(
        component_apps={"openshift": ["rhbk"]},
        component_options={"openshift": [], "rhbk": ["install", "realm"]},
        aap={"enabled": True},
        component_config={"rhbk": _rhbk_cfg()},
    ),
    "cert_manager": _base_preflight(
        component_apps={"openshift": ["cert_manager"]},
        component_options={"openshift": []},
        component_config={"cert_manager": {"mode": "cert"}},
    ),
    "openshift_storage_basic": _base_preflight(
        component_apps={"openshift": []},
        # Avoid options that auto-install against live clusters during generate.
        component_options={"openshift": ["console_banner"]},
        component_config={},
    ),
    "grafana": _base_preflight(
        component_apps={"openshift": ["grafana"]},
        component_options={"grafana": ["install"]},
        component_config={
            "grafana": {
                "hostname": "grafana.apps.example.test",
                "admin_password": "SYNTHETIC-grafana-admin",
            }
        },
    ),
    "quay": _base_preflight(
        component_apps={"openshift": ["quay"]},
        component_options={"quay": []},
        component_config={
            "quay": {
                "hostname": "quay.apps.example.test",
                "admin_user": "quayadmin",
                "admin_password": "SYNTHETIC-quay-admin",
            }
        },
    ),
    "satellite": _base_preflight(
        components=["satellite"],
        component_apps={"satellite": ["satellite"], "openshift": []},
        component_options={
            "satellite": ["satellite_server_install"],
        },
        component_config={
            "satellite": {
                "hostname": "sat.example.test",
                "admin_password": "SYNTHETIC-sat-admin",
            }
        },
    ),
    "idm": _base_preflight(
        components=["idm"],
        component_apps={"rhel": ["idm_server_install"], "openshift": []},
        component_options={"idm": ["idm_server_install"]},
        component_config={
            "idm": {
                "hostname": "idm.example.test",
                "admin_password": "SYNTHETIC-idm-admin",
            }
        },
    ),
    "multi_component": _base_preflight(
        component_apps={"openshift": ["rhbk", "grafana", "cert_manager"]},
        component_options={
            "openshift": [],
            "rhbk": ["install"],
            "grafana": ["install"],
        },
        component_config={
            "rhbk": _rhbk_cfg(),
            "grafana": {
                "hostname": "grafana.apps.example.test",
                "admin_password": "SYNTHETIC-grafana-admin",
            },
            "cert_manager": {"mode": "cert"},
        },
    ),
}


@pytest.fixture(scope="module")
def collections_path(tmp_path_factory) -> Path:
    """Build and install the collection once for the matrix (temp only).

    Prefer a home-backed temp root — host ``/tmp`` (tmpfs) is often quota-bound.
    """
    home_tmp = Path.home() / ".cache" / "ado-bootstrap-generate-tests"
    home_tmp.mkdir(parents=True, exist_ok=True)
    work = Path(tmp_path_factory.mktemp("ado-coll", numbered=True))
    # Remap under home when pytest defaulted to tmpfs /tmp.
    if str(work).startswith("/tmp/"):
        work = home_tmp / work.name
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
    out = work / "build"
    out.mkdir()
    install = work / "collections"
    install.mkdir()
    build = subprocess.run(
        [GALAXY, "collection", "build", str(ROOT), "--output-path", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert build.returncode == 0, build.stdout + build.stderr
    tarballs = sorted(out.glob("infra-automation_development_office-*.tar.gz"))
    assert tarballs, "collection build produced no tarball"
    # --no-deps: generation roles do not need Galaxy dependency resolution here;
    # live Hub/Galaxy installs remain operator-controlled.
    install_run = subprocess.run(
        [
            GALAXY,
            "collection",
            "install",
            str(tarballs[-1]),
            "-p",
            str(install),
            "--force",
            "--no-deps",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "ANSIBLE_COLLECTIONS_PATH": str(install),
            "ANSIBLE_HOME": str(work / "galaxy_home"),
        },
    )
    assert install_run.returncode == 0, install_run.stdout + install_run.stderr
    return install


def _run_generate(
    collections_path: Path,
    work: Path,
    preflight: dict,
    *,
    regenerate: bool = False,
) -> subprocess.CompletedProcess:
    env_name = str(preflight.get("environment") or "gen_test")
    # Match Preflight live Run flags: Using AAP → generate Contoller YAML;
    # Without AAP → playbooks + env vars only (no generate_aap_configs).
    using_aap = bool((preflight.get("aap") or {}).get("enabled"))
    gen_aap = "true" if using_aap else "false"
    use_aap = "true" if using_aap else "false"

    repo = work / "repo"
    if not regenerate:
        if repo.exists():
            shutil.rmtree(repo)
        repo.mkdir(parents=True)
    elif not repo.is_dir():
        raise FileNotFoundError(f"regenerate requested but repo missing: {repo}")
    preflight_path = repo / f"ado-preflight-{env_name}.json"
    preflight_path.write_text(json.dumps(preflight, indent=2), encoding="utf-8")

    playbook = repo / "run-ado-scaffolding.yml"
    playbook.write_text(
        textwrap.dedent(
            f"""\
            ---
            - name: Generate Bootstrap Repo (integration — no apply / no git push)
              hosts: localhost
              connection: local
              gather_facts: false
              vars:
                env: "{{{{ env | default('gen_test') }}}}"
                generate_env_vars: true
                generate_env_vars_force: true
                bootstrap_generate_env_vars_force: true
                generate_env_vars_use_aap: {use_aap}
                bootstrap_generate_env_vars_use_aap: {use_aap}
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
    (repo / "ansible.cfg").write_text(
        "[defaults]\nhost_key_checking = False\nretry_files_enabled = False\n"
        "interpreter_python = auto_silent\n",
        encoding="utf-8",
    )

    env = {
        **os.environ,
        "ANSIBLE_COLLECTIONS_PATH": str(collections_path),
        "ANSIBLE_ROLES_PATH": "",
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_FORCE_COLOR": "0",
        "ANSIBLE_HOME": str(work / "ansible_home"),
    }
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
            f"generate_aap_configs={gen_aap}",
            "-e",
            f"generate_env_vars_use_aap={use_aap}",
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


def _assert_ok(proc: subprocess.CompletedProcess, label: str) -> None:
    if proc.returncode != 0:
        raise AssertionError(
            f"{label} failed rc={proc.returncode}\n"
            f"--- stdout (tail) ---\n{proc.stdout[-8000:]}\n"
            f"--- stderr (tail) ---\n{proc.stderr[-4000:]}"
        )


@pytest.mark.parametrize("name", list(SCENARIOS.keys()))
def test_bootstrap_generate_matrix(collections_path: Path, tmp_path: Path, name: str) -> None:
    preflight = SCENARIOS[name]
    # Fix nested merges for component_apps when only openshift overridden above
    if "component_apps" in preflight and "openshift" in preflight["component_apps"]:
        apps = {
            "openshift": [],
            "rhel": [],
            "patching": [],
            "aws": [],
            "provision": [],
            "satellite": [],
        }
        apps.update(preflight["component_apps"])
        preflight = dict(preflight)
        preflight["component_apps"] = apps

    work = tmp_path / name
    work.mkdir()
    proc = _run_generate(collections_path, work, preflight)
    _assert_ok(proc, name)

    repo = work / "repo"
    env_name = preflight["environment"]
    playbooks = repo / "playbooks"
    assert playbooks.is_dir(), f"{name}: playbooks/ missing"

    if name.startswith("rhbk_"):
        orch = playbooks / "rhbk" / "ado-rhbk-orchestrate-bootstrap.yml"
        deploy = playbooks / "rhbk" / "ado-deploy-and-configure-bootstrap.yml"
        realm = playbooks / "rhbk" / "ado-manage-realm-bootstrap.yml"
        assert orch.is_file(), f"{name}: missing orchestrator parent seed"

        vars_path = repo / "group_vars" / "all" / env_name / "vars_rhbk.yml"
        assert vars_path.is_file(), f"{name}: vars_rhbk.yml missing"
        vars_data = yaml.safe_load(vars_path.read_text(encoding="utf-8")) or {}
        selected = vars_data.get("rhbk_selected_options")
        opts = preflight.get("component_options", {})
        if "rhbk" not in opts:
            assert selected == ["install"], f"{name}: legacy missing → install, got {selected}"
        else:
            assert selected == list(opts["rhbk"]), f"{name}: selected={selected}"

        assert vars_data.get("keycloak_login_events_exporter_enabled") is False

        # Child playbooks are selection-gated — only assert presence for authorized ops.
        if "install" in (selected or []):
            assert deploy.is_file(), f"{name}: missing Deploy child for Install"
        if "realm" in (selected or []):
            assert realm.is_file(), f"{name}: missing Realm child for Realm"
        if not selected:
            assert not deploy.is_file(), f"{name}: empty selection must not emit Deploy"
            assert not realm.is_file(), f"{name}: empty selection must not emit Realm"

        if name == "rhbk_install_realm_without_aap":
            assert selected == ["install", "realm"]
            assert "federation" not in selected
            assert "group_mapper" not in selected
            assert orch.read_text(encoding="utf-8").count("import_playbook") >= 2
            # Execution plan must include the FQCN parent exactly once (discovery).
            plan_path = repo / "component-run-plan.json"
            assert plan_path.is_file(), f"{name}: component-run-plan.json missing"
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            orch_steps = [
                step
                for step in plan.get("steps") or []
                if "ado-rhbk-orchestrate-bootstrap.yml"
                in str(step.get("playbook") or step.get("id") or "")
            ]
            assert len(orch_steps) == 1, (
                f"{name}: expected parent once in plan, got {len(orch_steps)} "
                f"from {[s.get('playbook') for s in plan.get('steps') or []]}"
            )
            playbooks = [
                str(step.get("playbook") or "")
                for step in plan.get("steps") or []
            ]
            assert any(
                p.endswith("ado-deploy-and-configure-bootstrap.yml") for p in playbooks
            ), f"{name}: Deploy child missing from plan"
            assert any(
                p.endswith("ado-manage-realm-bootstrap.yml") for p in playbooks
            ), f"{name}: Realm child missing from plan"
            # Supporting task file must never be an executable plan step.
            assert not any(
                "ado-rhbk-api-pre_tasks.yml" in p for p in playbooks
            ), f"{name}: task fragment leaked into execution plan"
            # Generated local_components.py must recognize FQCN imports.
            runner = (repo / "local_components.py").read_text(encoding="utf-8")
            assert "ansible.builtin.import_playbook" in runner
            assert "_is_runnable_play" in runner

        if name == "rhbk_install_realm_using_aap":
            jt_dir = repo / "configs" / "job_templates"
            assert jt_dir.is_dir(), f"{name}: job_templates missing"
            assert list(jt_dir.glob("*rhbk*")), f"{name}: expected RHBK JT seeds"
            wf_dir = repo / "configs" / "workflows"
            assert wf_dir.is_dir(), f"{name}: workflows missing"
            assert list(wf_dir.glob("*rhbk*")), f"{name}: expected RHBK workflow artifact"
            # Parent still exists on disk for CLI / Without AAP parity, and may
            # appear in the plan — Contoller dispatch must not use it (UI gate).
            plan_path = repo / "component-run-plan.json"
            if plan_path.is_file():
                plan = json.loads(plan_path.read_text(encoding="utf-8"))
                orch_steps = [
                    step
                    for step in plan.get("steps") or []
                    if "ado-rhbk-orchestrate-bootstrap.yml"
                    in str(step.get("playbook") or "")
                ]
                assert len(orch_steps) <= 1, (
                    f"{name}: parent must not be duplicated in plan"
                )


def test_existing_repo_regeneration(collections_path: Path, tmp_path: Path) -> None:
    preflight = SCENARIOS["rhbk_install_realm_without_aap"]
    work = tmp_path / "regen"
    work.mkdir()
    first = _run_generate(collections_path, work, preflight)
    _assert_ok(first, "initial generate")
    second = _run_generate(collections_path, work, preflight, regenerate=True)
    _assert_ok(second, "regenerate existing repo")
    orch = work / "repo" / "playbooks" / "rhbk" / "ado-rhbk-orchestrate-bootstrap.yml"
    assert orch.is_file()


def test_vars_vault_only_generation(collections_path: Path, tmp_path: Path) -> None:
    """Vars/vault-only still runs bootstrap_generate_env_vars (the failing task)."""
    preflight = SCENARIOS["rhbk_install_only_without_aap"]
    work = tmp_path / "vars_only"
    work.mkdir()
    repo = work / "repo"
    repo.mkdir()
    env_name = preflight["environment"]
    preflight_path = repo / f"ado-preflight-{env_name}.json"
    preflight_path.write_text(json.dumps(preflight, indent=2), encoding="utf-8")
    playbook = repo / "vars-only.yml"
    playbook.write_text(
        textwrap.dedent(
            """\
            ---
            - name: Vars/vault only generate
              hosts: localhost
              connection: local
              gather_facts: false
              vars:
                env: gen_test
                generate_env_vars: true
                bootstrap_generate_env_vars_force: true
                generate_playbooks: false
                generate_aap_configs: false
                apply_aap_configs: false
                bootstrap_controller_vars_only: true
                generate_env_vars_encrypt_vault_files: false
                bootstrap_generate_env_vars_encrypt_vault_files: false
              roles:
                - role: infra.automation_development_office.bootstrap_controller
            """
        ),
        encoding="utf-8",
    )
    (repo / "inventory").write_text("localhost ansible_connection=local\n", encoding="utf-8")
    env = {
        **os.environ,
        "ANSIBLE_COLLECTIONS_PATH": str(collections_path),
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_HOME": str(work / "ah"),
    }
    proc = subprocess.run(
        [
            ANSIBLE,
            str(playbook),
            "-i",
            str(repo / "inventory"),
            "-e",
            f"preflight_json={preflight_path}",
            "-e",
            "bootstrap_controller_vars_only=true",
            "-e",
            "generate_env_vars_encrypt_vault_files=false",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(repo),
        check=False,
    )
    _assert_ok(proc, "vars_only")
    vars_path = repo / "group_vars" / "all" / env_name / "vars_rhbk.yml"
    assert vars_path.is_file()
    data = yaml.safe_load(vars_path.read_text(encoding="utf-8"))
    assert data.get("rhbk_selected_options") == ["install"]
