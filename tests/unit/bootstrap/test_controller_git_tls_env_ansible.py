"""Ansible-executed Contoller Git TLS AWX_TASK_ENV merge against a mock API.

Covers successful GET/PATCH, preservation of existing env keys, HTTP failures,
malformed AWX_TASK_ENV, PATCH failure, already-configured bypass, and bypass
disabled. No live AAP. Limit pytest concurrency externally to two workers.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PLAYBOOK = ROOT / "tests/unit/bootstrap/playbooks/controller_git_tls_env_mock.yml"
TASKS = ROOT / "roles/bootstrap_controller/tasks"

ANSIBLE = shutil.which("ansible-playbook") or str(
    Path.home() / ".local" / "bin" / "ansible-playbook"
)
HAVE_ANSIBLE = Path(ANSIBLE).exists()


class MockJobsState:
    def __init__(
        self,
        *,
        get_status: int = 200,
        awx_task_env: dict | object | None = None,
        patch_status: int = 200,
        drop_get: bool = False,
    ) -> None:
        self.get_status = get_status
        self.awx_task_env = {} if awx_task_env is None else awx_task_env
        self.patch_status = patch_status
        self.drop_get = drop_get
        self.get_count = 0
        self.patch_count = 0
        self.last_patch_body: dict | None = None


def _make_handler(state: MockJobsState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

        def _auth_ok(self) -> bool:
            auth = self.headers.get("Authorization", "")
            return auth.startswith("Bearer ") and auth.split(" ", 1)[1].strip() == "oauth-token"

        def _read_json(self):
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def _send(self, code: int, payload: dict | list | None = None) -> None:
            body = b""
            if payload is not None:
                body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            state.get_count += 1
            if state.drop_get:
                self.close_connection = True
                return
            if not self._auth_ok():
                self._send(401, {"detail": "Unauthorized"})
                return
            if state.get_status != 200:
                self._send(state.get_status, {"detail": f"GET {state.get_status}"})
                return
            if isinstance(state.awx_task_env, dict) or state.awx_task_env is None:
                payload = {"AWX_TASK_ENV": state.awx_task_env if state.awx_task_env is not None else {}}
            else:
                payload = {"AWX_TASK_ENV": state.awx_task_env}
            self._send(200, payload)

        def do_PATCH(self) -> None:  # noqa: N802
            state.patch_count += 1
            if not self._auth_ok():
                self._send(401, {"detail": "Unauthorized"})
                return
            body = self._read_json()
            state.last_patch_body = body
            if state.patch_status != 200:
                self._send(state.patch_status, {"detail": f"PATCH {state.patch_status}"})
                return
            env = body.get("AWX_TASK_ENV") if isinstance(body, dict) else {}
            if isinstance(env, dict):
                state.awx_task_env = dict(env)
            self._send(200, {"AWX_TASK_ENV": state.awx_task_env})

    return Handler


def _run_playbook(
    *,
    bypass: bool = True,
    projects: bool = True,
    get_status: int = 200,
    awx_task_env: dict | object | None = None,
    patch_status: int = 200,
    drop_get: bool = False,
) -> subprocess.CompletedProcess[str]:
    state = MockJobsState(
        get_status=get_status,
        awx_task_env=awx_task_env,
        patch_status=patch_status,
        drop_get=drop_get,
    )
    handler = _make_handler(state)
    server = HTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix="ado-git-tls-") as tmp:
            tmp_path = Path(tmp)
            env = os.environ.copy()
            env["HOME"] = str(tmp_path)
            env["XDG_CACHE_HOME"] = str(tmp_path / "xdg-cache")
            env["ANSIBLE_LOCAL_TMP"] = str(tmp_path / "ansible-tmp")
            env["ANSIBLE_REMOTE_TMP"] = str(tmp_path / "ansible-tmp")
            env["ANSIBLE_FORCE_COLOR"] = "0"
            env["ANSIBLE_HOST_KEY_CHECKING"] = "False"
            env["PYTHONUSERBASE"] = str(tmp_path / "py-user")
            env["ADO_MOCK_CONTROLLER_URL"] = f"http://127.0.0.1:{port}"
            env["ADO_MOCK_CONTROLLER_PASSWORD"] = "adminpass"
            env["ADO_MOCK_CONTROLLER_OAUTH"] = "oauth-token"
            env["ADO_MOCK_GIT_TLS_BYPASS"] = "true" if bypass else "false"
            env["ADO_MOCK_CONTROLLER_PROJECTS"] = "1" if projects else "0"
            env["ADO_BOOTSTRAP_CONTROLLER_TASKS"] = str(TASKS)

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
            proc.state = state  # type: ignore[attr-defined]
            return proc
    finally:
        server.shutdown()


@pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")
def test_git_tls_successful_get_patch_preserves_existing_keys() -> None:
    proc = _run_playbook(
        bypass=True,
        awx_task_env={"HTTP_PROXY": "http://proxy.example:8080", "CUSTOM": "keep-me"},
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    state = proc.state  # type: ignore[attr-defined]
    assert state.get_count == 1
    assert state.patch_count == 1
    assert state.last_patch_body is not None
    env = state.last_patch_body.get("AWX_TASK_ENV") or {}
    assert env.get("HTTP_PROXY") == "http://proxy.example:8080"
    assert env.get("CUSTOM") == "keep-me"
    assert str(env.get("GIT_SSL_NO_VERIFY")).lower() in {"1", "true", "yes"}
    assert "Applied Contoller-wide AWX_TASK_ENV.GIT_SSL_NO_VERIFY=true" in proc.stdout


@pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")
@pytest.mark.parametrize("status", [401, 403, 404, 500])
def test_git_tls_get_http_errors_fail_when_bypass_requested(status: int) -> None:
    proc = _run_playbook(bypass=True, get_status=status)
    assert proc.returncode != 0
    state = proc.state  # type: ignore[attr-defined]
    assert state.patch_count == 0
    assert "could not be read safely" in proc.stdout or "could not be read safely" in proc.stderr


@pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")
def test_git_tls_get_transport_failure_fails_when_bypass_requested() -> None:
    proc = _run_playbook(bypass=True, drop_get=True)
    assert proc.returncode != 0
    state = proc.state  # type: ignore[attr-defined]
    assert state.patch_count == 0


@pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")
def test_git_tls_malformed_awx_task_env_fails() -> None:
    proc = _run_playbook(bypass=True, awx_task_env=["not", "a", "dict"])
    assert proc.returncode != 0
    state = proc.state  # type: ignore[attr-defined]
    assert state.patch_count == 0
    assert "unexpected shape" in proc.stdout or "unexpected shape" in proc.stderr


@pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")
def test_git_tls_patch_failure_fails_without_success_message() -> None:
    proc = _run_playbook(bypass=True, awx_task_env={"KEEP": "1"}, patch_status=500)
    assert proc.returncode != 0
    assert "Applied Contoller-wide AWX_TASK_ENV.GIT_SSL_NO_VERIFY=true" not in proc.stdout
    assert "PATCH" in proc.stdout or "PATCH" in proc.stderr


@pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")
def test_git_tls_already_configured_skips_patch() -> None:
    proc = _run_playbook(
        bypass=True,
        awx_task_env={"GIT_SSL_NO_VERIFY": "true", "HTTP_PROXY": "http://proxy"},
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    state = proc.state  # type: ignore[attr-defined]
    assert state.patch_count == 0
    assert "no PATCH is required" in proc.stdout


@pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")
def test_git_tls_bypass_disabled_never_patches() -> None:
    proc = _run_playbook(
        bypass=False,
        awx_task_env={"HTTP_PROXY": "http://proxy"},
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    state = proc.state  # type: ignore[attr-defined]
    assert state.patch_count == 0
    assert "Applied Contoller-wide AWX_TASK_ENV.GIT_SSL_NO_VERIFY=true" not in proc.stdout


@pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")
def test_git_tls_bypass_disabled_warns_when_already_set() -> None:
    proc = _run_playbook(
        bypass=False,
        awx_task_env={"GIT_SSL_NO_VERIFY": "true"},
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    state = proc.state  # type: ignore[attr-defined]
    assert state.patch_count == 0
    assert "will not clear" in proc.stdout


@pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")
def test_git_tls_missing_awx_task_env_treated_as_empty_dict() -> None:
    """GET 200 with empty AWX_TASK_ENV → merge into {} and PATCH."""
    proc = _run_playbook(bypass=True, awx_task_env={})
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    state = proc.state  # type: ignore[attr-defined]
    assert state.patch_count == 1
    assert (state.last_patch_body or {}).get("AWX_TASK_ENV", {}).get("GIT_SSL_NO_VERIFY")
