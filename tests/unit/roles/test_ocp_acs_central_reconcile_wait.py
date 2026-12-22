"""Central reconciliation diagnostics for ocp_acs.

Renders the role's real condition classification tasks. A string variable
named ``namespace`` is set on purpose: Jinja ``namespace()`` must not be used.
"""
from __future__ import annotations

import json
import os
import pwd
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
MAIN_TASKS = ROOT / "roles/ocp_acs/tasks/main.yml"
WAIT_TASKS = ROOT / "roles/ocp_acs/tasks/wait-central-db.yml"
POLL_TASKS = ROOT / "roles/ocp_acs/tasks/wait-central-db-poll.yml"
CLASSIFY_TASKS = (
    "Classify Central reconciliation conditions",
    "Collect terminal Central conditions",
    "Mark Central reconciliation as terminal or still in progress",
    "Record whether central-db is Ready",
)


def _task_code(path: Path) -> str:
    return "\n".join(
        line
        for line in path.read_text().splitlines()
        if not line.lstrip().startswith("#")
    )


def _progressing_conditions() -> list[dict]:
    return [
        {
            "type": "Available",
            "status": "False",
            "reason": "NoWorkloads",
            "message": "No workloads found",
        },
        {"type": "Deployed", "status": "False"},
        {"type": "Initialized", "status": "True"},
        {
            "type": "Irreconcilable",
            "status": "False",
            "reason": "ReconcileError",
        },
        {"type": "Paused", "status": "False"},
        {
            "type": "Progressing",
            "status": "True",
            "reason": "Reconciling",
            "message": "Reconciliation in progress",
        },
        {"type": "ReleaseFailed", "status": "Unknown"},
        {"type": "Tainted", "status": "False"},
    ]


def _unsafe_rbac_conditions() -> list[dict]:
    return [
        {
            "type": "Available",
            "status": "False",
            "reason": "NoWorkloads",
            "message": "No workloads found",
        },
        {"type": "Deployed", "status": "False"},
        {"type": "Initialized", "status": "True"},
        {
            "type": "Irreconcilable",
            "status": "True",
            "reason": "ReconcileError",
            "message": (
                "terminal error: tainted resource: The operator could not "
                "verify that RBAC was safe for this resource."
            ),
        },
        {
            "type": "Progressing",
            "status": "True",
            "reason": "Reconciling",
            "message": "Reconciliation in progress",
        },
        {
            "type": "Tainted",
            "status": "True",
            "reason": "UnsafeRBAC",
            "message": (
                "The operator could not verify that RBAC was safe for this "
                "resource."
            ),
        },
    ]


def _healthy_conditions() -> list[dict]:
    return [
        {"type": "Available", "status": "True", "reason": "Available"},
        {"type": "Deployed", "status": "True"},
        {"type": "Initialized", "status": "True"},
        {"type": "Irreconcilable", "status": "False"},
        {"type": "Progressing", "status": "False"},
        {"type": "Tainted", "status": "False"},
    ]


def _ready_db_pods() -> list[dict]:
    return [
        {
            "metadata": {"name": "central-db-0"},
            "status": {
                "conditions": [{"type": "Ready", "status": "True"}],
            },
        }
    ]


def _classify(conditions: list[dict], pods: list[dict]) -> dict:
    poll_tasks = yaml.safe_load(POLL_TASKS.read_text())
    selected = []
    for task in poll_tasks:
        if task.get("name") not in CLASSIFY_TASKS:
            continue
        isolated = dict(task)
        isolated.pop("when", None)
        selected.append(isolated)
    assert len(selected) == len(CLASSIFY_TASKS)
    with tempfile.TemporaryDirectory(prefix="ado-acs-reconcile-") as tmp:
        work = Path(tmp)
        result_path = work / "result.json"
        play = [
            {
                "hosts": "localhost",
                "gather_facts": False,
                "vars": {
                    "namespace": "stackrox",
                    "ocp_acs_central_conditions": conditions,
                    "ocp_acs_central_db_pods": {"resources": pods},
                },
                "tasks": selected
                + [
                    {
                        "name": "Write classification",
                        "ansible.builtin.copy": {
                            "dest": str(result_path),
                            "content": (
                                "{{ {\n"
                                "  'terminal': ocp_acs_central_terminal_failure,\n"
                                "  'progressing': ocp_acs_central_progressing,\n"
                                "  'db_ready': ocp_acs_central_db_ready,\n"
                                "  'message': ocp_acs_central_terminal_message\n"
                                "} | to_json }}\n"
                            ),
                        },
                    }
                ],
            }
        ]
        play_path = work / "play.yml"
        play_path.write_text(yaml.safe_dump(play, sort_keys=False))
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
        msg = json.loads(result_path.read_text())
        return {
            "terminal": str(msg["terminal"]).lower() in ("true", "1"),
            "progressing": str(msg["progressing"]).lower() in ("true", "1"),
            "db_ready": str(msg["db_ready"]).lower() in ("true", "1"),
            "message": msg["message"],
        }


def test_wait_does_not_call_jinja_namespace() -> None:
    assert "namespace(" not in _task_code(WAIT_TASKS)
    assert "namespace(" not in _task_code(POLL_TASKS)


def test_reconcile_wait_runs_after_central_create() -> None:
    tasks = yaml.safe_load(MAIN_TASKS.read_text())
    names = [task.get("name") for task in tasks]
    cr_at = names.index("Deploy RHACS Central CR (adminPasswordSecret)")
    wait_at = names.index("Wait for Central reconciliation and central-db")
    deploy_at = names.index("Wait for central deployment to exist")
    assert cr_at < wait_at < deploy_at
    text = MAIN_TASKS.read_text()
    assert "wait-central-crd.yml" in text
    assert "Wait for RHACS Central CRD and API" in text
    assert "Wait for central deployment to be available" in text


def test_poll_keeps_central_db_label_query() -> None:
    text = POLL_TASKS.read_text()
    assert "app=central-db" in text
    assert "kind: Central" in text
    assert "IGNORE_UNSAFE_RBAC" not in text
    assert "roleAggregation" not in text


def test_timeout_and_terminal_fail_messages() -> None:
    text = WAIT_TASKS.read_text()
    assert "ocp_acs_wait_retries | default(18)" in text
    assert "Timed out waiting for central-db to become Ready" in text
    assert "Fail early when Central reconciliation is terminal" in text
    assert "RHSB-2026-022" in text
    assert "KCS 7151037" in text
    assert "IGNORE_UNSAFE_RBAC" in text
    assert "does not change cluster RBAC" in text
    assert "retries:" not in _task_code(WAIT_TASKS)
    assert "ocp_acs_wait_delay | default(10)" in POLL_TASKS.read_text()


def test_normal_progress_is_not_terminal() -> None:
    result = _classify(_progressing_conditions(), [])
    assert result["progressing"] is True
    assert result["terminal"] is False
    assert result["db_ready"] is False


def test_unsafe_rbac_taint_is_terminal() -> None:
    result = _classify(_unsafe_rbac_conditions(), [])
    assert result["terminal"] is True
    assert result["progressing"] is True
    assert "could not verify that RBAC was safe" in result["message"]


def test_healthy_install_is_ready_and_not_terminal() -> None:
    result = _classify(_healthy_conditions(), _ready_db_pods())
    assert result["terminal"] is False
    assert result["db_ready"] is True
    assert result["progressing"] is False


_STUB_MODULE = '''#!/usr/bin/python
from ansible.module_utils.basic import AnsibleModule
import json
import os
from pathlib import Path


def _load_state(path):
    data = json.loads(Path(path).read_text())
    data["polls"] = int(data.get("polls", 0))
    return data


def main():
    module = AnsibleModule(
        argument_spec=dict(
            api_version=dict(type="str"),
            kind=dict(type="str"),
            name=dict(type="str"),
            namespace=dict(type="str"),
            label_selectors=dict(type="list", elements="str"),
        )
    )
    state_path = os.environ["ACS_STUB_STATE"]
    state = _load_state(state_path)
    kind = (module.params.get("kind") or "").lower()
    if kind == "central":
        state["polls"] += 1
        Path(state_path).write_text(json.dumps(state))
        ready_after = int(state.get("ready_after") or 0)
        if state.get("mode") == "healthy" or (
            state.get("mode") == "progress_then_ready" and state["polls"] >= ready_after
        ):
            conditions = state["healthy_conditions"]
        elif state.get("mode") == "unsafe":
            conditions = state["unsafe_conditions"]
        else:
            conditions = state["progressing_conditions"]
        module.exit_json(
            changed=False,
            resources=[{"metadata": {"name": "central"}, "status": {"conditions": conditions}}],
        )
    pods = []
    if state.get("mode") == "healthy" or (
        state.get("mode") == "progress_then_ready"
        and int(state.get("polls") or 0) >= int(state.get("ready_after") or 0)
    ):
        pods = state["ready_pods"]
    module.exit_json(changed=False, resources=pods)


if __name__ == "__main__":
    main()
'''


def _ansible_env(work: Path) -> dict:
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
    env["ANSIBLE_LIBRARY"] = str(work / "library")
    Path(env["ANSIBLE_LOCAL_TEMP"]).mkdir(parents=True, exist_ok=True)
    return env


def _run_wait(mode: str, *, retries: int = 2, ready_after: int = 0) -> dict:
    with tempfile.TemporaryDirectory(prefix="ado-acs-wait-") as tmp:
        work = Path(tmp)
        tasks_dir = work / "tasks"
        library = work / "library"
        tasks_dir.mkdir()
        library.mkdir()
        poll = POLL_TASKS.read_text().replace(
            "kubernetes.core.k8s_info:", "acs_stub_k8s_info:"
        )
        (tasks_dir / "wait-central-db-poll.yml").write_text(poll)
        (tasks_dir / "wait-central-db.yml").write_text(WAIT_TASKS.read_text())
        stub_path = library / "acs_stub_k8s_info.py"
        stub_path.write_text(_STUB_MODULE)
        stub_path.chmod(0o755)
        state_path = work / "state.json"
        state_path.write_text(
            json.dumps(
                {
                    "mode": mode,
                    "polls": 0,
                    "ready_after": ready_after,
                    "progressing_conditions": _progressing_conditions(),
                    "unsafe_conditions": _unsafe_rbac_conditions(),
                    "healthy_conditions": _healthy_conditions(),
                    "ready_pods": _ready_db_pods(),
                }
            )
        )
        play = [
            {
                "hosts": "localhost",
                "gather_facts": False,
                "vars": {
                    "namespace": "stackrox",
                    "ocp_acs_namespace": "stackrox",
                    "ocp_acs_central_name": "central",
                    "ocp_acs_wait_retries": retries,
                    "ocp_acs_wait_delay": 0,
                },
                "tasks": [
                    {
                        "name": "Run Central reconciliation wait",
                        "ansible.builtin.include_tasks": str(
                            tasks_dir / "wait-central-db.yml"
                        ),
                    }
                ],
            }
        ]
        play_path = work / "play.yml"
        play_path.write_text(yaml.safe_dump(play, sort_keys=False))
        (work / "ansible.cfg").write_text(
            "[defaults]\ncollections_path = "
            + os.path.expanduser("~/.ansible/collections")
            + "\nlibrary = "
            + str(library)
            + "\n"
        )
        env = _ansible_env(work)
        env["ACS_STUB_STATE"] = str(state_path)
        completed = subprocess.run(
            ["ansible-playbook", str(play_path)],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        state = json.loads(state_path.read_text())
        return {
            "rc": completed.returncode,
            "output": completed.stdout + completed.stderr,
            "polls": int(state.get("polls") or 0),
        }


def test_wait_loop_continues_through_normal_progress() -> None:
    result = _run_wait("progress_then_ready", retries=3, ready_after=2)
    assert result["rc"] == 0, result["output"]
    assert result["polls"] == 2


def test_wait_loop_fails_early_on_unsafe_rbac() -> None:
    result = _run_wait("unsafe", retries=3)
    assert result["rc"] != 0
    assert result["polls"] == 1
    assert "could not verify that RBAC was safe" in result["output"]
    assert "IGNORE_UNSAFE_RBAC" in result["output"]
    assert "does not change cluster RBAC" in result["output"]


def test_wait_loop_accepts_healthy_install() -> None:
    result = _run_wait("healthy", retries=3)
    assert result["rc"] == 0, result["output"]
    assert result["polls"] == 1


def test_wait_loop_times_out_while_still_progressing() -> None:
    result = _run_wait("progress", retries=2)
    assert result["rc"] != 0
    assert result["polls"] == 3
    assert "Timed out waiting for central-db to become Ready" in result["output"]
    assert "Central Progressing: True" in result["output"]
    assert "will not deploy" not in result["output"]

