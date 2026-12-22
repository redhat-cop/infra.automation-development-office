"""Central CRD wait for ocp_acs.

Renders the role's real ``until`` expression. A string variable named
``namespace`` is set on purpose: Jinja ``namespace()`` must not be used.
"""
from __future__ import annotations

import json
import os
import pwd
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WAIT_TASKS = ROOT / "roles/ocp_acs/tasks/wait-central-crd.yml"
MAIN_TASKS = ROOT / "roles/ocp_acs/tasks/main.yml"


def _task_code(path: Path) -> str:
    return "\n".join(
        line
        for line in path.read_text().splitlines()
        if not line.lstrip().startswith("#")
    )


def _until_expression() -> str:
    text = _task_code(WAIT_TASKS)
    assert "namespace(" not in text, "ocp_acs CRD wait still calls Jinja namespace()"
    match = re.search(
        r"- name: Wait for RHACS Central CRD to be Established and served\n"
        r"      kubernetes\.core\.k8s_info:.*?until: >-\n"
        r"(?P<body>.*?)\n"
        r"      retries:",
        text,
        re.S,
    )
    assert match, "Central CRD until expression missing from ocp_acs"
    return textwrap.dedent(match.group("body"))


def _crd(
    *,
    present: bool = True,
    established: str | None = "True",
    served: bool | None = True,
    version: str = "v1alpha1",
) -> list:
    if not present:
        return []
    conditions = []
    if established is not None:
        conditions.append({"type": "Established", "status": established})
    versions = []
    if served is not None:
        versions.append({"name": version, "served": served, "storage": True})
    return [
        {
            "metadata": {"name": "centrals.platform.stackrox.io"},
            "status": {"conditions": conditions},
            "spec": {"versions": versions},
        }
    ]


def _ready(resources: list, expected: bool) -> bool:
    expr_lines = [
        "          " + line if line.strip() else ""
        for line in _until_expression().strip().splitlines()
    ]
    play = "\n".join(
        [
            "---",
            "- hosts: localhost",
            "  gather_facts: false",
            "  vars:",
            "    namespace: stackrox",
            f"    expected_crd_ready: {str(expected).lower()}",
            "    ocp_acs_central_api_version: v1alpha1",
            "    ocp_acs_central_crd:",
            f"      resources: {json.dumps(resources)}",
            "  tasks:",
            "    - name: Evaluate Central CRD wait expression",
            "      ansible.builtin.set_fact:",
            "        crd_ready: >-",
            "          {{",
            *expr_lines,
            "          }}",
            "    - name: Central CRD wait expression matches expected state",
            "      ansible.builtin.assert:",
            "        that:",
            "          - (crd_ready | bool) == expected_crd_ready",
            "",
        ]
    )
    with tempfile.TemporaryDirectory(prefix="ado-acs-crd-") as tmp:
        work = Path(tmp)
        play_path = work / "play.yml"
        play_path.write_text(play)
        (work / "ansible.cfg").write_text(
            "[defaults]\ncollections_path = "
            + os.path.expanduser("~/.ansible/collections")
            + "\n"
        )
        env = os.environ.copy()
        env.pop("PYTHONNOUSERSITE", None)
        env.pop("PYTHONSAFEPATH", None)
        home = pwd.getpwuid(os.getuid()).pw_dir
        py = f"python{sys.version_info.major}.{sys.version_info.minor}"
        user_site = str(Path(home) / f".local/lib/{py}/site-packages")
        if Path(user_site).is_dir():
            env["PYTHONPATH"] = user_site + os.pathsep + env.get("PYTHONPATH", "")
            env["HOME"] = home
        env["ANSIBLE_CONFIG"] = str(work / "ansible.cfg")
        env["ANSIBLE_COLLECTIONS_PATH"] = os.path.expanduser("~/.ansible/collections")
        env["ANSIBLE_LOCAL_TEMP"] = str(work / "ansible-tmp")
        env["ANSIBLE_STDOUT_CALLBACK"] = "default"
        env["ANSIBLE_NOCOLOR"] = "1"
        Path(env["ANSIBLE_LOCAL_TEMP"]).mkdir(parents=True, exist_ok=True)
        completed = subprocess.run(
            ["ansible-playbook", str(play_path)],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        output = completed.stdout + completed.stderr
        if completed.returncode != 0:
            raise AssertionError(output)
    return True


def test_wait_does_not_call_jinja_namespace() -> None:
    assert "namespace(" not in _task_code(WAIT_TASKS)


def test_crd_wait_runs_before_operand_resources() -> None:
    tasks = yaml.safe_load(MAIN_TASKS.read_text())
    names = [t.get("name") for t in tasks]
    wait_at = names.index("Wait for RHACS Central CRD and API")
    ns_at = names.index("Ensure ACS operand namespace exists")
    pvc_at = names.index("Ensure ACS Central / DB PVCs exist")
    secret_at = names.index(
        'Create Central admin password secret (plaintext "password" entry)'
    )
    cr_at = names.index("Deploy RHACS Central CR (adminPasswordSecret)")
    assert wait_at < ns_at < pvc_at < secret_at < cr_at


def test_retry_reuses_pvcs_and_admin_secret() -> None:
    text = MAIN_TASKS.read_text()
    assert "state: present" in text
    assert "Ensure ACS Central / DB PVCs exist" in text
    assert "Create Central admin password secret" in text
    assert "when: (ocp_acs_reinstall | default(false)) | bool" in text
    pvc_block = text.split("Ensure ACS Central / DB PVCs exist", 1)[1].split(
        "Create Central admin password secret", 1
    )[0]
    secret_block = text.split(
        "Create Central admin password secret", 1
    )[1].split("Deploy RHACS Central CR", 1)[0]
    assert "state: present" in pvc_block
    assert "state: present" in secret_block
    assert "ocp_acs_reinstall" not in pvc_block
    assert "ocp_acs_reinstall" not in secret_block


def test_wait_uses_operator_timeout_conventions() -> None:
    text = WAIT_TASKS.read_text()
    assert "operator_install_timeout | default(900)" in text
    assert "operator_poll_interval | default(10)" in text
    assert "Subscriptions:" in text
    assert "CSVs:" in text
    assert "Deployments:" in text
    assert "centrals.platform.stackrox.io" in text


def test_timeout_fails_closed_with_diagnostics() -> None:
    text = WAIT_TASKS.read_text()
    assert "Fail with actionable Central CRD readiness guidance" in text
    assert "Fail with actionable Central API discovery guidance" in text
    assert "ansible.builtin.fail:" in text
    assert "failed_when: false" in text


@pytest.mark.parametrize(
    ("resources", "expected"),
    [
        (_crd(present=False), False),
        (_crd(established=None, served=True), False),
        (_crd(established="False", served=True), False),
        (_crd(established="True", served=False), False),
        (_crd(established="True", served=True, version="v1"), False),
        (_crd(established="True", served=True), True),
    ],
)
def test_crd_wait_states(resources, expected) -> None:
    assert _ready(resources, expected)


def test_delayed_crd_readiness_sequence() -> None:
    sequence = [
        (_crd(present=False), False),
        (_crd(established="False", served=False), False),
        (_crd(established="True", served=False), False),
        (_crd(established="True", served=True), True),
    ]
    for resources, expected in sequence:
        assert _ready(resources, expected)


def test_csv_succeeded_crd_not_ready_is_rejected() -> None:
    # CSV Succeeded is the operator wait. This CRD wait still requires
    # Established + served v1alpha1.
    assert _ready(_crd(established="False", served=True), False)
    assert _ready(_crd(present=False), False)
