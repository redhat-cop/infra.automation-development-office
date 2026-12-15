"""Ansible-executed Hub preflight publish guard regressions.

Runs ansible-playbook against host-side fixtures (no live Hub). Covers stale
path-fact isolation, 25-collection manifest routing, and incomplete-phase
failure messaging. Limit concurrency externally to two workers.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
PLAYBOOK = (
    ROOT
    / "tests/unit/bootstrap/playbooks/hub_preflight_publish_guards.yml"
)
MANIFEST = (
    ROOT / "roles/bootstrap_generate_playbook_repo/files/preflight_hub_collections.yml"
)
RESET = ROOT / "roles/bootstrap_controller/tasks/hub_pub_reset_iteration_facts.yml"
PUBLISH_ONE = ROOT / "roles/bootstrap_controller/tasks/publish_one_preflight_collection.yml"
PUSH_EE = ROOT / "roles/bootstrap_controller/tasks/push_hub_ee.yml"
APPLY = ROOT / "roles/bootstrap_controller/tasks/apply_aap_25_plus.yml"

ANSIBLE = shutil.which("ansible-playbook") or str(
    Path.home() / ".local" / "bin" / "ansible-playbook"
)
HAVE_ANSIBLE = Path(ANSIBLE).exists()

SELECTED_LIVE = [
    "kubernetes.core",
    "ansible.eda",
    "redhat.openshift",
    "redhat.satellite",
    "redhat.rhel_idm",
    "redhat.rhel_system_roles",
    "community.general",
    "community.crypto",
    "community.grafana",
    "amazon.aws",
    "community.hashi_vault",
    "community.kubernetes",
    "freeipa.ansible_freeipa",
    "ansible.posix",
    "ansible.utils",
    "grafana.grafana",
    "ansible.controller",
    "awx.awx",
    "infra.controller_configuration",
    "infra.aap_configuration",
    "infra.aap_utilities",
    "infra.rhacs_configuration",
    "ansible.platform",
    "ansible.hub",
    "containers.podman",
    "middleware_automation.keycloak",
    "middleware_automation.common",
]


def test_ansible_hub_preflight_publish_guards_playbook() -> None:
    if not HAVE_ANSIBLE:
        print("SKIP ansible-playbook not installed")
        return
    with tempfile.TemporaryDirectory(prefix="ado-hub-pub-guards-") as tmp:
        env = os.environ.copy()
        env["HOME"] = tmp
        env["XDG_CACHE_HOME"] = str(Path(tmp) / "xdg-cache")
        env["ANSIBLE_LOCAL_TMP"] = str(Path(tmp) / "ansible-tmp")
        env["ANSIBLE_REMOTE_TMP"] = str(Path(tmp) / "ansible-tmp")
        env["ANSIBLE_FORCE_COLOR"] = "0"
        proc = subprocess.run(
            [
                ANSIBLE,
                str(PLAYBOOK),
                "-i",
                "localhost,",
                "-c",
                "local",
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
            cwd=str(ROOT),
        )
        if proc.returncode != 0:
            raise AssertionError(
                "ansible-playbook hub_preflight_publish_guards failed:\n"
                f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )
        assert "Assert stale path facts cleared" in proc.stdout
        assert "Assert incomplete fail message is actionable" in proc.stdout


def test_manifest_covers_live_selected_hub_publishables() -> None:
    data = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    by_name = {
        row["name"]: row
        for row in data["collections"]
        if row.get("hub_publish")
        and row["name"] != "infra.automation_development_office"
    }
    # Do not hard-code the collection count — grow with SELECTED_LIVE / manifest.
    assert len(by_name) == len(SELECTED_LIVE)
    assert set(SELECTED_LIVE) == set(by_name)
    validated = [
        n
        for n, row in by_name.items()
        if row.get("hub_publish_repository", "validated") != "rh-certified"
    ]
    certified = [
        n
        for n, row in by_name.items()
        if row.get("hub_publish_repository") == "rh-certified"
    ]
    assert len(certified) == 4
    assert len(validated) == len(by_name) - len(certified)
    assert set(certified) == {
        "redhat.openshift",
        "redhat.satellite",
        "redhat.rhel_idm",
        "redhat.rhel_system_roles",
    }
    assert "middleware_automation.keycloak" in by_name
    assert "middleware_automation.common" in by_name


def test_reset_and_upload_guard_source_contracts() -> None:
    reset = RESET.read_text(encoding="utf-8")
    one = PUBLISH_ONE.read_text(encoding="utf-8")
    assert "bootstrap_controller_hub_pub_via_staging: false" in reset
    assert "bootstrap_controller_hub_pub_via_cross_repo_copy: false" in reset
    assert "include_tasks: hub_pub_reset_iteration_facts.yml" in one
    assert "Clear path flags when not publishing" in one
    # ADO / EE paths untouched by this correction
    assert "Never set headers to omit" in APPLY.read_text(encoding="utf-8")
    assert "docker-archive:/opt/ado-ee/ado-ee.docker.tar" in PUSH_EE.read_text(
        encoding="utf-8"
    )
