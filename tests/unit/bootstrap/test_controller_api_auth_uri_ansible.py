"""Ansible-executed Contoller URI auth helpers against a mock AAP API.

Covers admin-only Basic auth, OAuth Bearer auth, org ensure, registry
credential, EE registration, Galaxy credential + attach, and masked-password
updates. No live AAP. Limit pytest concurrency externally to two workers.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

ROOT = Path(__file__).resolve().parents[3]
PLAYBOOK = ROOT / "tests/unit/bootstrap/playbooks/controller_api_auth_uri_mock.yml"
TASKS = ROOT / "roles/bootstrap_controller/tasks"
PUSH_EE = ROOT / "roles/bootstrap_controller/tasks/push_hub_ee.yml"
ORG = ROOT / "roles/bootstrap_controller/tasks/ensure_controller_organization.yml"
GALAXY = ROOT / "roles/bootstrap_controller/tasks/apply_galaxy_hub_credentials.yml"

ANSIBLE = shutil.which("ansible-playbook") or str(
    Path.home() / ".local" / "bin" / "ansible-playbook"
)
HAVE_ANSIBLE = Path(ANSIBLE).exists()


class MockControllerState:
    def __init__(self) -> None:
        self.orgs: dict[str, dict] = {}
        self.cred_types = {
            "Container Registry": {"id": 17, "name": "Container Registry"},
            "Ansible Galaxy/Automation Hub API Token": {
                "id": 18,
                "name": "Ansible Galaxy/Automation Hub API Token",
            },
        }
        self.creds: dict[str, dict] = {}
        self.ees: dict[str, dict] = {}
        self.next_id = 100
        self.tokens_hit = 0
        self.auth_modes: list[str] = []

    def alloc_id(self) -> int:
        self.next_id += 1
        return self.next_id


def _make_handler(state: MockControllerState, require_oauth: bool):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

        def _auth_ok(self) -> bool:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                state.auth_modes.append("bearer")
                return auth.split(" ", 1)[1].strip() == "oauth-token"
            if auth.startswith("Basic "):
                state.auth_modes.append("basic")
                if require_oauth:
                    return False
                try:
                    raw = base64.b64decode(auth.split(" ", 1)[1]).decode()
                except Exception:
                    return False
                return raw == "admin:adminpass"
            # ansible.builtin.uri may send Basic via url_username without Authorization
            # when force_basic_auth is set — still check Authorization first.
            state.auth_modes.append("none")
            return False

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
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path.endswith("/tokens/") or path.endswith("/tokens"):
                state.tokens_hit += 1
                self._send(404, {"detail": "Not found"})
                return

            if not self._auth_ok():
                # Also accept Basic via url_username: ansible sends Authorization.
                # If missing, reject — mirrors AAP.
                self._send(401, {"detail": "Unauthorized"})
                return

            if "/organizations/" in path and path.rstrip("/").endswith("organizations"):
                name = (qs.get("name") or [""])[0]
                results = [o for o in state.orgs.values() if not name or o["name"] == name]
                self._send(200, {"count": len(results), "results": results})
                return

            if "/credential_types/" in path:
                name = (qs.get("name") or [""])[0]
                results = [
                    v for k, v in state.cred_types.items() if not name or k == name
                ]
                self._send(200, {"count": len(results), "results": results})
                return

            if "/credentials/" in path and path.rstrip("/").endswith("credentials"):
                name = (qs.get("name") or [""])[0]
                results = [c for c in state.creds.values() if not name or c["name"] == name]
                self._send(200, {"count": len(results), "results": results})
                return

            if "/execution_environments/" in path and path.rstrip("/").endswith(
                "execution_environments"
            ):
                name = (qs.get("name") or [""])[0]
                results = [e for e in state.ees.values() if not name or e["name"] == name]
                self._send(200, {"count": len(results), "results": results})
                return

            self._send(404, {"detail": f"no mock GET {path}"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path.endswith("/tokens/") or path.endswith("/tokens"):
                state.tokens_hit += 1
                self._send(404, {"detail": "Not found"})
                return
            if not self._auth_ok():
                self._send(401, {"detail": "Unauthorized"})
                return
            body = self._read_json()
            if path.rstrip("/").endswith("organizations"):
                org_id = state.alloc_id()
                org = {
                    "id": org_id,
                    "name": body.get("name", ""),
                    "galaxy_credentials": [],
                }
                state.orgs[str(org_id)] = org
                self._send(201, org)
                return
            if path.rstrip("/").endswith("credentials"):
                cred_id = state.alloc_id()
                cred = {
                    "id": cred_id,
                    "name": body.get("name", ""),
                    "description": body.get("description", ""),
                    "organization": body.get("organization"),
                    "credential_type": body.get("credential_type"),
                    "inputs": body.get("inputs", {}),
                }
                state.creds[str(cred_id)] = cred
                self._send(201, cred)
                return
            if path.rstrip("/").endswith("execution_environments"):
                ee_id = state.alloc_id()
                ee = {
                    "id": ee_id,
                    "name": body.get("name", ""),
                    "image": body.get("image", ""),
                    "description": body.get("description", ""),
                    "organization": body.get("organization"),
                    "credential": body.get("credential"),
                    "pull": body.get("pull", "missing"),
                    "summary_fields": {
                        "organization": {"id": body.get("organization")},
                        "credential": {"id": body.get("credential")},
                    },
                }
                state.ees[str(ee_id)] = ee
                self._send(201, ee)
                return
            self._send(404, {"detail": f"no mock POST {path}"})

        def do_PATCH(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if not self._auth_ok():
                self._send(401, {"detail": "Unauthorized"})
                return
            body = self._read_json()
            parts = [p for p in path.split("/") if p]
            if "credentials" in parts:
                cred_id = parts[parts.index("credentials") + 1]
                cred = state.creds.get(cred_id)
                if not cred:
                    self._send(404, {"detail": "missing cred"})
                    return
                if "description" in body:
                    cred["description"] = body["description"]
                if "inputs" in body:
                    # Merge; never replace missing password keys with empty
                    merged = dict(cred.get("inputs") or {})
                    for key, value in (body.get("inputs") or {}).items():
                        if value in ("", "$encrypted$", "[redacted]"):
                            continue
                        merged[key] = value
                    cred["inputs"] = merged
                self._send(200, cred)
                return
            if "organizations" in parts:
                org_id = parts[parts.index("organizations") + 1]
                org = state.orgs.get(org_id)
                if not org:
                    self._send(404, {"detail": "missing org"})
                    return
                if "galaxy_credentials" in body:
                    org["galaxy_credentials"] = body["galaxy_credentials"]
                if "description" in body:
                    self._send(400, {"detail": "Unable to update organization"})
                    return
                self._send(200, org)
                return
            if "execution_environments" in parts:
                ee_id = parts[parts.index("execution_environments") + 1]
                ee = state.ees.get(ee_id)
                if not ee:
                    self._send(404, {"detail": "missing ee"})
                    return
                ee.update({k: v for k, v in body.items() if k != "summary_fields"})
                ee["summary_fields"] = {
                    "organization": {"id": ee.get("organization")},
                    "credential": {"id": ee.get("credential")},
                }
                self._send(200, ee)
                return
            self._send(404, {"detail": f"no mock PATCH {path}"})

    return Handler


def _run_playbook(*, oauth: str = "", expect_oauth: bool = False) -> subprocess.CompletedProcess[str]:
    state = MockControllerState()
    handler = _make_handler(state, require_oauth=False)
    server = HTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix="ado-ctrl-uri-") as tmp:
            tmp_path = Path(tmp)
            coll_root = tmp_path / "collections" / "ansible_collections" / "infra"
            coll_root.mkdir(parents=True)
            target = coll_root / "automation_development_office"
            target.symlink_to(ROOT)

            env = os.environ.copy()
            env["HOME"] = str(tmp_path)
            env["XDG_CACHE_HOME"] = str(tmp_path / "xdg-cache")
            env["ANSIBLE_LOCAL_TMP"] = str(tmp_path / "ansible-tmp")
            env["ANSIBLE_REMOTE_TMP"] = str(tmp_path / "ansible-tmp")
            env["ANSIBLE_FORCE_COLOR"] = "0"
            env["ANSIBLE_COLLECTIONS_PATH"] = str(tmp_path / "collections")
            env["ANSIBLE_HOST_KEY_CHECKING"] = "False"
            env["ADO_MOCK_CONTROLLER_URL"] = f"http://127.0.0.1:{port}"
            env["ADO_MOCK_CONTROLLER_PASSWORD"] = "adminpass"
            env["ADO_MOCK_CONTROLLER_OAUTH"] = oauth
            env["ADO_MOCK_EXPECT_OAUTH"] = "1" if expect_oauth else "0"
            env["ADO_BOOTSTRAP_CONTROLLER_TASKS"] = str(TASKS)
            # Keep PYTHONUSERBASE / cache out of the repo
            env["PYTHONUSERBASE"] = str(tmp_path / "py-user")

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
def test_controller_uri_helpers_admin_basic_auth() -> None:
    proc = _run_playbook(oauth="", expect_oauth=False)
    if proc.returncode != 0:
        raise AssertionError(
            "admin-only Contoller URI playbook failed:\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    state = proc.state  # type: ignore[attr-defined]
    assert state.tokens_hit == 0
    assert "basic" in state.auth_modes
    assert "DEV" in {o["name"] for o in state.orgs.values()}
    assert any(c["name"] == "DEV-EE" for c in state.creds.values())
    assert any(c["name"] == "DEV Galaxy" for c in state.creds.values())
    assert any(e["name"] == "ado-ee" for e in state.ees.values())
    # Masked password update must not wipe stored secret
    registry = next(c for c in state.creds.values() if c["name"] == "DEV-EE")
    assert registry["inputs"].get("password") == "registry-secret"


@pytest.mark.skipif(not HAVE_ANSIBLE, reason="ansible-playbook not installed")
def test_controller_uri_helpers_oauth_bearer() -> None:
    proc = _run_playbook(oauth="oauth-token", expect_oauth=True)
    if proc.returncode != 0:
        raise AssertionError(
            "OAuth Contoller URI playbook failed:\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    state = proc.state  # type: ignore[attr-defined]
    assert state.tokens_hit == 0
    assert "bearer" in state.auth_modes


def test_source_contracts_no_ansible_controller_modules_for_hub_ee() -> None:
    ee = PUSH_EE.read_text(encoding="utf-8")
    assert "ansible.controller.credential" not in ee
    assert "ansible.controller.execution_environment" not in ee
    assert "ensure_controller_credential_uri.yml" in ee
    assert "ensure_controller_ee_uri.yml" in ee
    assert "check_hub_ee_image_equivalence.yml" in ee
    equivalence = (
        ROOT / "roles/bootstrap_controller/tasks/check_hub_ee_image_equivalence.yml"
    ).read_text(encoding="utf-8")
    # Must use FQCN — short filter names are not discoverable from role tasks
    # without a play-level collections: entry (Preflight runtime failure mode).
    assert (
        "infra.automation_development_office.hub_ee_images_equivalent" in equivalence
    )
    assert (
        "infra.automation_development_office.hub_ee_inspect_error_kind" in equivalence
    )
    assert "| hub_ee_images_equivalent(" not in equivalence
    assert "| hub_ee_inspect_error_kind" not in equivalence

    org = ORG.read_text(encoding="utf-8")
    assert "\n  ansible.controller.organization:" not in org
    assert "Create when missing (Contoller API)" in org
    assert "never mask failures" in org.lower()

    galaxy = GALAXY.read_text(encoding="utf-8")
    assert "\n  ansible.controller.credential:" not in galaxy
    assert "ensure_controller_credential_uri.yml" in galaxy
    assert "attach_galaxy_credentials_uri.yml" in galaxy
