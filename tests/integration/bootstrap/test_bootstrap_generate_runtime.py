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
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
ANSIBLE = shutil.which("ansible-playbook")
GALAXY = shutil.which("ansible-galaxy")
RESOLVER = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/resolve_static_playbook_imports.py"
)
sys.path.insert(0, str(RESOLVER.parent))
import resolve_static_playbook_imports as rsi  # noqa: E402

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
    "rhbk_select_all_without_aap": _base_preflight(
        component_apps={"openshift": ["rhbk"]},
        component_options={
            "openshift": [],
            "rhbk": [
                "install",
                "standalone",
                "realm",
                "federation",
                "idp",
                "client_scopes",
                "group_mapper",
                "client_mappers",
                "client",
            ],
        },
        aap={"enabled": False},
        component_config={"rhbk": _rhbk_cfg()},
    ),
    "rhbk_client_only_without_aap": _base_preflight(
        component_apps={"openshift": ["rhbk"]},
        component_options={"openshift": [], "rhbk": ["client"]},
        aap={"enabled": False},
        component_config={"rhbk": _rhbk_cfg()},
    ),
    "rhbk_federation_only_without_aap": _base_preflight(
        component_apps={"openshift": ["rhbk"]},
        component_options={"openshift": [], "rhbk": ["federation"]},
        aap={"enabled": False},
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


def _assert_rhbk_static_import_graph(repo: Path) -> None:
    """Permanent gate: generated RHBK parent static import closure must exist."""
    orch = repo / "playbooks" / "rhbk" / "ado-rhbk-orchestrate-bootstrap.yml"
    errors = rsi.validate_generated_import_graph(repo / "playbooks", [orch])
    assert not errors, "static import graph incomplete:\n" + "\n".join(errors)


def _assert_rhbk_parent_syntax_check(
    collections_path: Path, repo: Path, orch: Path
) -> None:
    """Real ansible-playbook --syntax-check against the generated parent."""
    env = {
        **os.environ,
        "ANSIBLE_COLLECTIONS_PATH": str(collections_path),
        "ANSIBLE_ROLES_PATH": "",
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_FORCE_COLOR": "0",
        "ANSIBLE_HOME": str(repo / ".ansible-syntax-home"),
    }
    inv = repo / "inventory"
    if not inv.is_file():
        inv.write_text("localhost ansible_connection=local\n", encoding="utf-8")
    proc = subprocess.run(
        [
            ANSIBLE,
            "--syntax-check",
            str(orch),
            "-i",
            str(inv),
            "-e",
            "env=gen_test",
            "-e",
            "state=present",
            "-e",
            '{"rhbk_selected_options":[]}',
            "-e",
            "keycloak_login_events_exporter_enabled=false",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(repo),
        check=False,
    )
    assert proc.returncode == 0, (
        "generated RHBK parent syntax-check failed\n"
        f"stdout:\n{proc.stdout[-4000:]}\nstderr:\n{proc.stderr[-4000:]}"
    )


def _assert_defective_selection_only_repo_fails_import_graph(repo: Path) -> None:
    """Prove the pre-fix inventory (parent + selected children only) is invalid."""
    rhbk = repo / "playbooks" / "rhbk"
    keep = {
        "ado-rhbk-orchestrate-bootstrap.yml",
        "ado-deploy-and-configure-bootstrap.yml",
        "ado-manage-realm-bootstrap.yml",
        "ado-enable-realm-bootstrap.yml",
        "ado-rhbk-api-pre_tasks.yml",
    }
    defective = repo.parent / "defective-selection-only" / "playbooks" / "rhbk"
    if defective.exists():
        shutil.rmtree(defective.parent.parent)
    defective.mkdir(parents=True)
    for name in keep:
        src = rhbk / name
        if src.is_file():
            (defective / name).write_text(
                src.read_text(encoding="utf-8"), encoding="utf-8"
            )
    orch = defective / "ado-rhbk-orchestrate-bootstrap.yml"
    errors = rsi.validate_generated_import_graph(
        defective.parent, [orch]
    )
    assert errors, (
        "selection-only generation shape must fail import-graph validation"
    )
    # Syntax-check against the defective tree must also fail.
    env = {
        **os.environ,
        "ANSIBLE_LOCALHOST_WARNING": "False",
        "ANSIBLE_FORCE_COLOR": "0",
        "ANSIBLE_HOME": str(repo.parent / "defective-ansible-home"),
    }
    inv = repo.parent / "defective-selection-only" / "inventory"
    inv.write_text("localhost ansible_connection=local\n", encoding="utf-8")
    proc = subprocess.run(
        [
            ANSIBLE,
            "--syntax-check",
            str(orch),
            "-i",
            str(inv),
            "-e",
            "env=gen_test",
            "-e",
            '{"rhbk_selected_options":["install","realm"]}',
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(repo.parent / "defective-selection-only"),
        check=False,
    )
    assert proc.returncode != 0, (
        "defective selection-only repo must fail ansible-playbook --syntax-check"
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
        standalone = (
            playbooks / "rhbk" / "ado-install-rhbk-standalone-bootstrap.yml"
        )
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

        # Parent static import graph must exist on disk for Ansible parse, even
        # when children are unselected (when: false does not skip file load).
        _assert_rhbk_static_import_graph(repo)
        _assert_rhbk_parent_syntax_check(collections_path, repo, orch)

        if "install" in (selected or []):
            assert deploy.is_file(), f"{name}: missing Deploy child for Install"
        if "realm" in (selected or []):
            assert realm.is_file(), f"{name}: missing Realm child for Realm"
        # Empty authorization still keeps parse deps on disk; they must not be
        # in the execution plan as authorized/selectable operations.
        if not selected:
            assert deploy.is_file(), (
                f"{name}: empty selection still requires Deploy parse dependency"
            )
            assert standalone.is_file(), (
                f"{name}: empty selection still requires standalone parse dependency"
            )
            plan_path = repo / "component-run-plan.json"
            assert plan_path.is_file(), f"{name}: component-run-plan.json missing"
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            plan_playbooks = [
                str(step.get("playbook") or "")
                for step in plan.get("steps") or []
            ]
            assert not any(
                p.endswith("ado-deploy-and-configure-bootstrap.yml")
                for p in plan_playbooks
            ), f"{name}: empty selection must not expose Deploy in plan"
            assert not any(
                p.endswith("ado-manage-realm-bootstrap.yml")
                for p in plan_playbooks
            ), f"{name}: empty selection must not expose Realm in plan"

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
            plan_playbooks = [
                str(step.get("playbook") or "")
                for step in plan.get("steps") or []
            ]
            assert any(
                p.endswith("ado-deploy-and-configure-bootstrap.yml")
                for p in plan_playbooks
            ), f"{name}: Deploy child missing from plan"
            assert any(
                p.endswith("ado-manage-realm-bootstrap.yml")
                for p in plan_playbooks
            ), f"{name}: Realm child missing from plan"
            # Parse-only deps must exist on disk but stay out of the plan.
            assert standalone.is_file(), f"{name}: standalone parse dep missing"
            assert not any(
                p.endswith("ado-install-rhbk-standalone-bootstrap.yml")
                for p in plan_playbooks
            ), f"{name}: standalone must not appear in execution plan"
            assert not any(
                p.endswith("ado-realm-bootstrap.yml") for p in plan_playbooks
            ), f"{name}: federation must not appear in execution plan"
            # Supporting task file must never be an executable plan step.
            assert not any(
                "ado-rhbk-api-pre_tasks.yml" in p for p in plan_playbooks
            ), f"{name}: task fragment leaked into execution plan"
            # Install + Realm keeps the established 1-of-4 plan shape.
            assert len(plan_playbooks) == 4, (
                f"{name}: expected 4 plan steps (parent+deploy+realm+enable), "
                f"got {len(plan_playbooks)}: {plan_playbooks}"
            )
            # Generated local_components.py must recognize FQCN imports.
            runner = (repo / "local_components.py").read_text(encoding="utf-8")
            assert "ansible.builtin.import_playbook" in runner
            assert "_is_runnable_play" in runner
            # Prove the previous defective inventory fails import validation.
            _assert_defective_selection_only_repo_fails_import_graph(repo)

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

        if name == "rhbk_client_only_without_aap":
            plan_path = repo / "component-run-plan.json"
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            plan_playbooks = [
                str(step.get("playbook") or "")
                for step in plan.get("steps") or []
            ]
            assert any(
                p.endswith("ado-manage-client-bootstrap.yml") for p in plan_playbooks
            ), f"{name}: client must be in plan"
            assert not any(
                p.endswith("ado-deploy-and-configure-bootstrap.yml")
                for p in plan_playbooks
            ), f"{name}: Deploy must stay parse-only for client-only"

        if name == "rhbk_select_all_without_aap":
            plan_path = repo / "component-run-plan.json"
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            plan_playbooks = [
                str(step.get("playbook") or "")
                for step in plan.get("steps") or []
            ]
            # Product gate: standalone selection emits RHEL install, not OCP Deploy.
            # Deploy remains on disk as a parse dependency of the parent.
            assert (playbooks / "rhbk" / "ado-deploy-and-configure-bootstrap.yml").is_file()
            assert not any(
                p.endswith("ado-deploy-and-configure-bootstrap.yml")
                for p in plan_playbooks
            ), f"{name}: OCP Deploy must not be authorized when standalone is selected"
            for required in (
                "ado-install-rhbk-standalone-bootstrap.yml",
                "ado-manage-realm-bootstrap.yml",
                "ado-realm-bootstrap.yml",
                "ado-manage-client-bootstrap.yml",
            ):
                assert any(
                    p.endswith(required) for p in plan_playbooks
                ), f"{name}: missing authorized {required} in plan"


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


def test_regeneration_after_changing_selected_operations(
    collections_path: Path, tmp_path: Path
) -> None:
    """Install-only → Install+Realm must expand authorization without breaking parse."""
    work = tmp_path / "regen_ops"
    work.mkdir()
    first_pf = SCENARIOS["rhbk_install_only_without_aap"]
    first = _run_generate(collections_path, work, first_pf)
    _assert_ok(first, "install-only generate")
    repo = work / "repo"
    plan1 = json.loads((repo / "component-run-plan.json").read_text(encoding="utf-8"))
    plan1_paths = [str(s.get("playbook") or "") for s in plan1.get("steps") or []]
    assert any(p.endswith("ado-deploy-and-configure-bootstrap.yml") for p in plan1_paths)
    assert not any(p.endswith("ado-manage-realm-bootstrap.yml") for p in plan1_paths)

    second_pf = SCENARIOS["rhbk_install_realm_without_aap"]
    second = _run_generate(collections_path, work, second_pf, regenerate=True)
    _assert_ok(second, "install+realm regenerate")
    _assert_rhbk_static_import_graph(repo)
    plan2 = json.loads((repo / "component-run-plan.json").read_text(encoding="utf-8"))
    plan2_paths = [str(s.get("playbook") or "") for s in plan2.get("steps") or []]
    assert any(p.endswith("ado-manage-realm-bootstrap.yml") for p in plan2_paths)
    assert len(plan2_paths) == 4
    vars_data = yaml.safe_load(
        (repo / "group_vars" / "all" / "gen_test" / "vars_rhbk.yml").read_text(
            encoding="utf-8"
        )
    )
    assert vars_data.get("rhbk_selected_options") == ["install", "realm"]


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
