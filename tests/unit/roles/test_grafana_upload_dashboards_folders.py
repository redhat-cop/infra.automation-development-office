"""Dashboard upload ensures destination folders and uses the real UID."""

from __future__ import annotations

import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
UPLOAD = ROOT / "roles/grafana_upload_dashboards/tasks/grafana-upload-dashboards.yml"
ONE = ROOT / "roles/grafana_upload_dashboards/tasks/upload-dashboard.yml"
ENSURE = ROOT / "roles/grafana_upload_dashboards/tasks/ensure-dashboard-folders.yml"
ENSURE_ONE = ROOT / "roles/grafana_upload_dashboards/tasks/ensure-one-dashboard-folder.yml"
DASH_PLAY = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/grafana"
    / "ado-deploy-dashboards-bootstrap.yml"
)
ANSIBLE = shutil.which("ansible-playbook")


def test_dashboard_upload_ensures_folders_before_import() -> None:
    upload = UPLOAD.read_text(encoding="utf-8")
    ensure = ENSURE.read_text(encoding="utf-8")
    one = ENSURE_ONE.read_text(encoding="utf-8")
    dash = ONE.read_text(encoding="utf-8")
    play = DASH_PLAY.read_text(encoding="utf-8")
    assert "ensure-dashboard-folders.yml" in upload
    assert upload.index("ensure-dashboard-folders.yml") < upload.index(
        "upload-dashboard.yml"
    )
    assert "/api/folders" in ensure
    assert "already exists with uid" in one
    assert "/api/folders" in one
    assert "grafana_upload_dashboards_folder_uid_by_name" in dash
    assert "~ '-folder'" not in dash
    assert "grafana_manage_folders" not in play
    assert "grafana_upload_dashboards" in play


class _GrafanaState:
    def __init__(self) -> None:
        self.folders: list[dict[str, str]] = []
        self.folder_posts = 0
        self.dashboard_posts: list[dict] = []


def _make_handler(state: _GrafanaState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        def _send(self, code: int, payload) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/api/health":
                self._send(200, {"database": "ok"})
                return
            if self.path == "/api/datasources":
                self._send(200, [])
                return
            if self.path == "/api/folders":
                self._send(200, state.folders)
                return
            self._send(404, {"message": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            payload = self._read_json()
            if self.path == "/api/folders":
                title = str(payload.get("title") or "")
                uid = str(payload.get("uid") or "")
                existing = next(
                    (row for row in state.folders if row["title"] == title),
                    None,
                )
                if existing:
                    self._send(412, {"message": "folder already exists"})
                    return
                state.folders.append({"title": title, "uid": uid})
                state.folder_posts += 1
                self._send(200, {"title": title, "uid": uid})
                return
            if self.path == "/api/dashboards/db":
                folder_uid = str(payload.get("folderUid") or "")
                known = {row["uid"] for row in state.folders}
                if folder_uid and folder_uid not in known:
                    self._send(400, {"message": "folder not found"})
                    return
                state.dashboard_posts.append(payload)
                self._send(200, {"status": "success", "uid": "ado-folder-test"})
                return
            self._send(404, {"message": "not found"})

    return Handler


def _start_https(state: _GrafanaState) -> tuple[ThreadingHTTPServer, Path, int]:
    cert_dir = Path(tempfile.mkdtemp(prefix="grafana-folder-cert-"))
    cert = cert_dir / "cert.pem"
    key = cert_dir / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "1",
            "-nodes",
            "-subj",
            "/CN=127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certfile=str(cert), keyfile=str(key))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, cert_dir, int(server.server_address[1])


def _run_upload(tmp_path: Path, port: int) -> subprocess.CompletedProcess[str]:
    collections = tmp_path / "collections"
    dest = collections / "ansible_collections" / "infra" / "automation_development_office"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.symlink_to(ROOT, target_is_directory=True)
    dash_dir = tmp_path / "dashboards" / "Applications"
    dash_dir.mkdir(parents=True, exist_ok=True)
    (dash_dir / "folder-test.json").write_text(
        json.dumps(
            {
                "title": "Folder Test",
                "uid": "ado-folder-test",
                "schemaVersion": 39,
                "panels": [],
            }
        ),
        encoding="utf-8",
    )
    playbooks = tmp_path / "playbooks" / "grafana"
    playbooks.mkdir(parents=True, exist_ok=True)
    playbook = playbooks / "upload.yml"
    playbook.write_text(
        "\n".join(
            [
                "---",
                "- name: Upload test dashboard",
                "  hosts: localhost",
                "  gather_facts: false",
                "  roles:",
                "    - role: infra.automation_development_office.grafana_upload_dashboards",
                "",
            ]
        ),
        encoding="utf-8",
    )
    cfg = tmp_path / "ansible.cfg"
    cfg.write_text(
        "[defaults]\n"
        f"collections_path = {collections}\n"
        "retry_files_enabled = False\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["ANSIBLE_CONFIG"] = str(cfg)
    env["ANSIBLE_COLLECTIONS_PATH"] = str(collections)
    env["ANSIBLE_LOCAL_TEMP"] = str(tmp_path / "ansible-local")
    env["ANSIBLE_REMOTE_TEMP"] = str(tmp_path / "ansible-remote")
    env["ANSIBLE_RETRY_FILES_ENABLED"] = "0"
    vault_pass = tmp_path / "vault-pass"
    vault_pass.write_text("unused\n", encoding="utf-8")
    env["ANSIBLE_VAULT_PASSWORD_FILE"] = str(vault_pass)
    return subprocess.run(
        [
            ANSIBLE,
            str(playbook),
            "-e",
            f"grafana_hostname=127.0.0.1:{port}",
            "-e",
            "grafana_admin_user=admin",
            "-e",
            "grafana_admin_password=test",
            "-e",
            "grafana_validate_certs=false",
            "-e",
            json.dumps(
                {
                    "grafana_folders": [
                        {
                            "name": "Applications",
                            "source_type": "path",
                            "source": ".",
                            "dashboards_path": "dashboards/Applications",
                            "datasource_mode": "none",
                        }
                    ]
                }
            ),
        ],
        check=False,
        capture_output=True,
        text=True,
        env=env,
        cwd=str(tmp_path),
    )


@pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")
def test_missing_folder_is_created_then_dashboard_uploads(tmp_path: Path) -> None:
    state = _GrafanaState()
    server, cert_dir, port = _start_https(state)
    try:
        result = _run_upload(tmp_path, port)
        assert result.returncode == 0, result.stdout + result.stderr
        assert state.folder_posts == 1
        assert state.folders == [
            {"title": "Applications", "uid": "Applications-folder"}
        ]
        assert state.dashboard_posts
        assert state.dashboard_posts[0]["folderUid"] == "Applications-folder"
    finally:
        server.shutdown()
        shutil.rmtree(cert_dir, ignore_errors=True)


@pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")
def test_existing_folder_uid_is_reused(tmp_path: Path) -> None:
    state = _GrafanaState()
    state.folders = [{"title": "Applications", "uid": "custom-apps-uid"}]
    server, cert_dir, port = _start_https(state)
    try:
        result = _run_upload(tmp_path, port)
        assert result.returncode == 0, result.stdout + result.stderr
        assert state.folder_posts == 0
        assert state.dashboard_posts
        assert state.dashboard_posts[0]["folderUid"] == "custom-apps-uid"
    finally:
        server.shutdown()
        shutil.rmtree(cert_dir, ignore_errors=True)


@pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")
def test_repeated_dashboard_upload_reuses_folder(tmp_path: Path) -> None:
    state = _GrafanaState()
    server, cert_dir, port = _start_https(state)
    try:
        first = _run_upload(tmp_path, port)
        assert first.returncode == 0, first.stdout + first.stderr
        second = _run_upload(tmp_path, port)
        assert second.returncode == 0, second.stdout + second.stderr
        assert state.folder_posts == 1
        assert len(state.dashboard_posts) == 2
        assert {row["folderUid"] for row in state.dashboard_posts} == {
            "Applications-folder"
        }
    finally:
        server.shutdown()
        shutil.rmtree(cert_dir, ignore_errors=True)
