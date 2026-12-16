# SPDX-License-Identifier: GPL-3.0-or-later
"""Roles that need a credential obtain one; none ships a working default.

ocp_quay: supplied value, then the credentials Secret, then the config of an earlier install,
then a generated value. An existing database whose password is unknown stops the run.
install_dirsrv / ocp_dev_hub: the value is supplied, found in the cluster, or generated.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

ROLES = Path(__file__).resolve().parents[3] / "roles"
QUAY_VALUES = ROLES / "ocp_quay" / "tasks" / "resolve_db_credentials_values.yml"
RHBK_VALUES = ROLES / "install_rhbk" / "tasks" / "resolve_db_credentials_values.yml"

ANSIBLE = shutil.which("ansible-playbook") or str(Path.home() / ".local" / "bin" / "ansible-playbook")


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def _run_values(tmp_path: Path, values_file: Path, out_expr: str, **inputs) -> subprocess.CompletedProcess[str]:
    play = tmp_path / "play.yml"
    play.write_text(
        textwrap.dedent(
            f"""
            - hosts: localhost
              gather_facts: false
              vars:
                postgres_secret_name: keycloak-db-secret
                ocp_quay_db_credentials_secret: quay-db-credentials
              tasks:
                - ansible.builtin.include_tasks: {values_file}
                  vars: {json.dumps(inputs)}
                - ansible.builtin.copy:
                    dest: {tmp_path}/out.json
                    content: >-
                      {{{{ {out_expr} | to_json }}}}
                  no_log: true
            """
        ),
        encoding="utf-8",
    )
    env = {**os.environ, "ANSIBLE_LOCALHOST_WARNING": "False", "ANSIBLE_HOME": str(tmp_path / "ah")}
    return subprocess.run([ANSIBLE, str(play)], capture_output=True, text=True, env=env, check=False)


def _run_quay(tmp_path: Path, **inputs) -> subprocess.CompletedProcess[str]:
    return _run_values(
        tmp_path,
        QUAY_VALUES,
        "{'password': ocp_quay_db_password_effective, 'key': ocp_quay_database_secret_key_effective}",
        **inputs,
    )


def _run_rhbk(tmp_path: Path, **inputs) -> subprocess.CompletedProcess[str]:
    return _run_values(
        tmp_path,
        RHBK_VALUES,
        "{'password': ocp_rhbk_db_password_effective, 'user': ocp_rhbk_db_user_effective}",
        **inputs,
    )


def _result(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "out.json").read_text())


@pytest.mark.skipif(not Path(ANSIBLE).exists(), reason="ansible-playbook not installed")
class TestQuayDatabaseCredentials:
    base = {"ocp_quay_db_credentials_data": {}, "ocp_quay_existing_config_data": {}}

    def test_fresh_install_generates_strong_values(self, tmp_path: Path) -> None:
        proc = _run_quay(tmp_path, **self.base, ocp_quay_postgres_exists=False)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        out = _result(tmp_path)
        assert len(out["password"]) >= 32 and len(out["key"]) >= 48
        assert out["password"].isalnum() and out["key"].isalnum()

    def test_supplied_values_win(self, tmp_path: Path) -> None:
        proc = _run_quay(
            tmp_path,
            **self.base,
            ocp_quay_postgres_exists=False,
            ocp_quay_db_password="synthetic-supplied-password",
            ocp_quay_database_secret_key="synthetic-supplied-key",
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert _result(tmp_path) == {"password": "synthetic-supplied-password", "key": "synthetic-supplied-key"}

    def test_stored_secret_is_reused_so_reruns_do_not_rotate(self, tmp_path: Path) -> None:
        proc = _run_quay(
            tmp_path,
            ocp_quay_db_credentials_data={
                "db-password": _b64("synthetic-stored-password"),
                "database-secret-key": _b64("synthetic-stored-key"),
            },
            ocp_quay_existing_config_data={},
            ocp_quay_postgres_exists=True,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert _result(tmp_path) == {"password": "synthetic-stored-password", "key": "synthetic-stored-key"}

    def test_earlier_install_credentials_are_adopted(self, tmp_path: Path) -> None:
        legacy = yaml.safe_dump(
            {
                "DB_URI": "postgresql://quay:synthetic-legacy-password@postgres-db:5432/quay",
                "DATABASE_SECRET_KEY": "synthetic-legacy-key",
            }
        )
        proc = _run_quay(
            tmp_path,
            ocp_quay_db_credentials_data={},
            ocp_quay_existing_config_data={"config.yaml": _b64(legacy)},
            ocp_quay_postgres_exists=True,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert _result(tmp_path) == {"password": "synthetic-legacy-password", "key": "synthetic-legacy-key"}

    def test_existing_database_with_unknown_password_fails_clearly(self, tmp_path: Path) -> None:
        proc = _run_quay(tmp_path, **self.base, ocp_quay_postgres_exists=True)
        assert proc.returncode != 0
        assert "password could not be found" in proc.stdout + proc.stderr
        assert "ocp_quay_db_password" in proc.stdout + proc.stderr


def _text(*parts: str) -> str:
    return (ROLES.joinpath(*parts)).read_text(encoding="utf-8")


@pytest.mark.skipif(not Path(ANSIBLE).exists(), reason="ansible-playbook not installed")
class TestRhbkDatabaseCredentials:
    base = {"ocp_rhbk_db_credentials_data": {}}

    def test_fresh_install_generates_strong_password(self, tmp_path: Path) -> None:
        proc = _run_rhbk(tmp_path, **self.base, ocp_rhbk_postgres_exists=False)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        out = _result(tmp_path)
        assert len(out["password"]) >= 32 and out["password"].isalnum()
        assert out["user"] == "keycloak"

    def test_supplied_password_wins(self, tmp_path: Path) -> None:
        proc = _run_rhbk(
            tmp_path,
            **self.base,
            ocp_rhbk_postgres_exists=False,
            ocp_rhbk_db_password="synthetic-supplied-rhbk-db",
            ocp_rhbk_db_user="kc_custom",
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert _result(tmp_path) == {
            "password": "synthetic-supplied-rhbk-db",
            "user": "kc_custom",
        }

    def test_stored_secret_is_reused_so_reruns_do_not_rotate(self, tmp_path: Path) -> None:
        proc = _run_rhbk(
            tmp_path,
            ocp_rhbk_db_credentials_data={
                "password": _b64("synthetic-stored-rhbk-db"),
                "username": _b64("keycloak"),
            },
            ocp_rhbk_postgres_exists=True,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert _result(tmp_path) == {
            "password": "synthetic-stored-rhbk-db",
            "user": "keycloak",
        }

    def test_existing_database_with_unknown_password_fails_clearly(self, tmp_path: Path) -> None:
        proc = _run_rhbk(tmp_path, **self.base, ocp_rhbk_postgres_exists=True)
        assert proc.returncode != 0
        combined = proc.stdout + proc.stderr
        assert "password could not be found" in combined
        assert "keycloak-db-secret" in combined

    def test_conflicting_supplied_password_fails_clearly(self, tmp_path: Path) -> None:
        proc = _run_rhbk(
            tmp_path,
            ocp_rhbk_db_credentials_data={
                "password": _b64("synthetic-stored-rhbk-db"),
                "username": _b64("keycloak"),
            },
            ocp_rhbk_postgres_exists=True,
            ocp_rhbk_db_password="different-custom-password",
        )
        assert proc.returncode != 0
        combined = proc.stdout + proc.stderr
        assert "different" in combined.lower() or "conflict" in combined.lower() or "does not match" in combined or "different password" in combined


def test_rhbk_install_resolves_credentials_before_secret_create() -> None:
    tasks = _text("install_rhbk", "tasks", "install-rhbk-operator.yml")
    assert "guard_and_resolve_db_credentials.yml" in tasks
    assert tasks.index("guard_and_resolve_db_credentials.yml") < tasks.index(
        "Create Keycloak DB Secret"
    )
    assert "changeme" not in tasks.lower()


def test_rhbk_deploy_playbook_resolves_credentials_before_namespace_and_operator() -> None:
    """Complete generated playbook path — not only mutations inside install_rhbk."""
    playbook = (
        ROLES
        / "bootstrap_generate_playbook_repo"
        / "files"
        / "playbooks"
        / "rhbk"
        / "ado-deploy-and-configure-bootstrap.yml"
    ).read_text(encoding="utf-8")
    resolve_idx = playbook.index("guard_and_resolve_db_credentials.yml")
    pin_idx = playbook.index("Pin resolved RHBK database password")
    ns_idx = playbook.index("Ensure RHBK namespace exists")
    og_idx = playbook.index("Create RHBK OperatorGroup")
    sub_idx = playbook.index("Subscribe RHBK operator")
    install_idx = playbook.index("Install RHBK Keycloak CR (OpenShift)")
    assert resolve_idx < pin_idx < ns_idx < og_idx < sub_idx < install_idx
    assert "ocp_rhbk_db_password: \"{{ ocp_rhbk_db_password_effective }}\"" in playbook


def test_rhbk_guard_skips_reresolve_when_effective_password_already_pinned() -> None:
    guard = _text("install_rhbk", "tasks", "guard_and_resolve_db_credentials.yml")
    assert "ocp_rhbk_db_password_effective" in guard
    assert "resolve_db_credentials.yml" in guard
    # Skip re-resolve when an earlier playbook pin already set the effective value.
    assert "when:" in guard
    assert "| length) == 0" in guard or "length) == 0" in guard.replace(" ", "")


@pytest.mark.skipif(not Path(ANSIBLE).exists(), reason="ansible-playbook not installed")
def test_rhbk_pinned_effective_password_is_not_regenerated(tmp_path: Path) -> None:
    """Interrupted install resume: pin then re-include guard — password must stay put."""
    play = tmp_path / "play.yml"
    guard = ROLES / "install_rhbk" / "tasks" / "guard_and_resolve_db_credentials.yml"
    play.write_text(
        textwrap.dedent(
            f"""
            - hosts: localhost
              gather_facts: false
              vars:
                postgres_secret_name: keycloak-db-secret
                ocp_rhbk_admin_password: Chosen-admin-1
                ocp_rhbk_db_password: ''
                ocp_rhbk_db_credentials_data: {{}}
                ocp_rhbk_postgres_exists: false
              tasks:
                - ansible.builtin.set_fact:
                    ocp_rhbk_db_password_effective: AlreadyPinnedPassword123456789012
                    ocp_rhbk_db_user_effective: keycloak
                  no_log: true
                - ansible.builtin.include_tasks: {guard}
                - ansible.builtin.copy:
                    dest: {tmp_path}/out.json
                    content: >-
                      {{{{ {{'password': ocp_rhbk_db_password_effective}} | to_json }}}}
                  no_log: true
            """
        ),
        encoding="utf-8",
    )
    env = {**os.environ, "ANSIBLE_LOCALHOST_WARNING": "False", "ANSIBLE_HOME": str(tmp_path / "ah")}
    proc = subprocess.run([ANSIBLE, str(play)], capture_output=True, text=True, env=env, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _result(tmp_path)["password"] == "AlreadyPinnedPassword123456789012"


@pytest.mark.skipif(not Path(ANSIBLE).exists(), reason="ansible-playbook not installed")
def test_rhbk_admin_password_change_does_not_require_db_rotation(tmp_path: Path) -> None:
    """Stored DB Secret is reused even when only the admin password is newly supplied."""
    proc = _run_rhbk(
        tmp_path,
        ocp_rhbk_db_credentials_data={
            "password": _b64("stable-db-password-unchanged"),
            "username": _b64("keycloak"),
        },
        ocp_rhbk_postgres_exists=True,
        ocp_rhbk_db_password="",
        ocp_rhbk_admin_password="Brand-new-admin-password",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _result(tmp_path)["password"] == "stable-db-password-unchanged"


def test_quay_postgres_reads_its_password_from_the_credentials_secret() -> None:
    tasks = _text("ocp_quay", "tasks", "install-quay-operator.yml")
    assert "secretKeyRef" in tasks
    assert "quaypass" not in tasks
    template = _text("ocp_quay", "templates", "quay-config.yaml.j2")
    assert "ocp_quay_db_password_effective" in template
    assert "ocp_quay_database_secret_key_effective" in template


def test_quay_config_render_never_prints_the_database_credentials() -> None:
    for name in ("install-quay-operator.yml", "configure-quay-oidc.yml"):
        doc = yaml.safe_load(_text("ocp_quay", "tasks", name))

        def walk(node):
            if isinstance(node, dict):
                if "ansible.builtin.set_fact" in node and "quay-config.yaml.j2" in json.dumps(node):
                    yield node
                for value in node.values():
                    yield from walk(value)
            elif isinstance(node, list):
                for item in node:
                    yield from walk(item)

        renders = list(walk(doc))
        assert renders, name
        assert all(task.get("no_log") is True for task in renders), name


def test_dirsrv_test_user_password_is_supplied_or_generated() -> None:
    template = _text("install_dirsrv", "templates", "test-user.ldif.j2")
    assert "install_dirsrv_test_user_password_effective" in template
    tasks = _text("install_dirsrv", "tasks", "main.yml")
    assert "test_user_password" in tasks
    assert "ansible.builtin.password" in tasks
    assert "rm -f /tmp/test-user.ldif" in tasks


def test_dev_hub_backend_secret_has_no_shipped_default() -> None:
    defaults = yaml.safe_load(_text("ocp_dev_hub", "defaults", "main.yml"))
    assert defaults["dev_hub_backend_secret"] == ""
    tasks = _text("ocp_dev_hub", "tasks", "install-dev-hub.yml")
    assert "ocp_dev_hub_backend_secret_effective" in tasks
    assert 'BACKEND_SECRET: "{{ dev_hub_backend_secret }}"' not in tasks
    vault = _text("bootstrap_generate_env_vars", "templates", "component_vault.yml.j2")
    assert "changeme" not in vault.lower()
