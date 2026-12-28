"""Dashboard uploads resolve the same saved hostname in both execution modes."""

from __future__ import annotations

import json
import os
import shutil
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
PLAYBOOKS = ROOT / "roles/bootstrap_generate_playbook_repo/files/playbooks/grafana"
UPLOAD = ROOT / "roles/grafana_upload_dashboards/tasks/grafana-upload-dashboards.yml"
ANSIBLE = shutil.which("ansible-playbook")

pytestmark = pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")


def write_yaml(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


@pytest.fixture
def grafana(tmp_path: Path):
    requests: list[tuple[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, status, data):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            requests.append(("GET", self.path))
            if self.path == "/api/health":
                self.respond(200, {"database": "ok"})
            elif self.path == "/api/datasources":
                self.respond(200, [])
            elif self.path == "/api/folders":
                self.respond(200, [{"title": "Applications", "uid": "apps"}])
            else:
                self.respond(404, {})

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            requests.append(("POST", self.path))
            self.respond(200, {"status": "success", "uid": "test"})

    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(cert), "-days", "1",
            "-subj", "/CN=127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert), str(key))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"127.0.0.1:{server.server_port}", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def environment(tmp_path: Path) -> dict[str, str]:
    collections = tmp_path / "collections"
    dest = collections / "ansible_collections/infra/automation_development_office"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.symlink_to(ROOT, target_is_directory=True)
    cfg = tmp_path / "ansible.cfg"
    cfg.write_text(
        "[defaults]\n"
        f"collections_path = {collections}\n"
        "retry_files_enabled = False\n"
        "stdout_callback = default\n",
        encoding="utf-8",
    )
    password = tmp_path / "vault-pass"
    password.write_text("test-vault-password\n", encoding="utf-8")
    password.chmod(0o600)
    env = os.environ.copy()
    env.update(
        {
            "ANSIBLE_CONFIG": str(cfg),
            "ANSIBLE_COLLECTIONS_PATH": str(collections),
            "ANSIBLE_LOCAL_TEMP": str(tmp_path / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(tmp_path / "ansible-remote"),
            "ANSIBLE_VAULT_PASSWORD_FILE": str(password),
            "ANSIBLE_RETRY_FILES_ENABLED": "0",
            "ANSIBLE_NOCOLOR": "1",
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        }
    )
    return env


def run_playbook(tmp_path: Path, playbook: Path, env: dict, extra: dict):
    return subprocess.run(
        [
            ANSIBLE, "-i", "localhost,", "-c", "local", str(playbook),
            "--vault-password-file", env["ANSIBLE_VAULT_PASSWORD_FILE"],
            "-e", json.dumps(extra),
        ],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=180,
        check=False,
    )


@pytest.mark.parametrize("mode", ["controller", "local-orchestrated"])
def test_dashboard_playbook_uses_saved_hostname(tmp_path: Path, grafana, mode: str):
    host, requests = grafana
    env = environment(tmp_path)
    play_dir = tmp_path / "playbooks/grafana"
    play_dir.mkdir(parents=True)
    dashboard = play_dir / "ado-deploy-dashboards-bootstrap.yml"
    shutil.copyfile(PLAYBOOKS / dashboard.name, dashboard)

    dashboards = tmp_path / "dashboards/Applications"
    dashboards.mkdir(parents=True)
    (dashboards / "test.json").write_text(
        json.dumps({"title": "Test", "uid": "test", "panels": []}),
        encoding="utf-8",
    )

    group = tmp_path / "group_vars/all/dev"
    write_yaml(
        group / "infra_config_vars.yml",
        {
            "host": "https://api.example.test:6443",
            "verify_ssl": False,
            "app_domain": "apps.example.test",
            "apps_domain": "apps.example.test",
        },
    )
    vault = group / "vault_openshift.yml"
    write_yaml(vault, {"token": "test-token", "vault_grafana_test_hostname": host})
    write_yaml(group / "vault_grafana.yml", {"grafana_admin_password": "test"})

    reference = "{{ vault_grafana_test_hostname }}"
    write_yaml(
        group / "vars_grafana.yml",
        {
            "hostname": reference,
            "grafana_hostname": reference,
            "grafana_install_hostname": reference,
            "components_env": {"grafana": {"hostname": reference}},
            "grafana_group_cluster_dashboards": False,
            "grafana_folders": [
                {
                    "name": "Applications",
                    "source_type": "path",
                    "source": ".",
                    "dashboards_path": "dashboards/Applications",
                    "datasource_mode": "none",
                }
            ],
        },
    )
    vault_cli = str(Path(ANSIBLE).with_name("ansible-vault"))
    subprocess.run(
        [vault_cli, "encrypt", str(vault)],
        check=True,
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )

    playbook = dashboard
    extra = {"env": "dev", "state": "present", "labels": ["DEV"]}
    if mode == "local-orchestrated":
        install = yaml.safe_load(
            (PLAYBOOKS / "ado-deploy-install-bootstrap.yml").read_text(encoding="utf-8")
        )[0]
        normalize = next(
            task for task in install["pre_tasks"]
            if task["name"] == "ADO | Normalize Grafana OpenShift hostname"
        )
        write_yaml(
            play_dir / "prior-install.yml",
            [
                {
                    "name": "Previous local installation normalizes the hostname",
                    "hosts": "localhost",
                    "gather_facts": False,
                    "vars_files": install["vars_files"],
                    "vars": {"component": "grafana"},
                    "tasks": [normalize],
                }
            ],
        )
        playbook = play_dir / "orchestrate.yml"
        write_yaml(
            playbook,
            [
                {"ansible.builtin.import_playbook": "prior-install.yml"},
                {"ansible.builtin.import_playbook": dashboard.name},
            ],
        )
        extra = {"env": "dev"}

    result = run_playbook(tmp_path, playbook, env, extra)
    assert result.returncode == 0, result.stdout + result.stderr
    assert ("GET", "/api/health") in requests
    assert ("POST", "/api/dashboards/db") in requests


@pytest.mark.parametrize(
    ("variables", "expected"),
    [
        (
            {"grafana_hostname": "primary.example.test", "grafana_install_hostname": "other.example.test"},
            "primary.example.test",
        ),
        ({"grafana_hostname": "", "grafana_install_hostname": "fallback.example.test"}, "fallback.example.test"),
        ({"grafana_install_hostname": "fallback.example.test"}, "fallback.example.test"),
        ({}, ""),
    ],
)
def test_dashboard_hostname_fallbacks(tmp_path: Path, variables: dict, expected: str):
    env = environment(tmp_path)
    tasks = yaml.safe_load(UPLOAD.read_text(encoding="utf-8"))
    names = {
        "Resolve Grafana hostname for dashboard API check",
        "Wait for Grafana API before dashboard upload",
    }
    selected = [task for task in tasks if task.get("name") in names]
    probe = tmp_path / "roles/probe/tasks"
    output = tmp_path / "result.txt"
    write_yaml(
        probe / "main.yml",
        [
            {
                "name": "Record hostname received by included role",
                "ansible.builtin.copy": {
                    "content": "{{ grafana_install_hostname }}\n",
                    "dest": str(output),
                    "mode": "0600",
                },
            }
        ],
    )
    selected[-1]["ansible.builtin.include_role"] = {"name": "probe"}
    write_yaml(tmp_path / "saved.yml", variables)
    playbook = tmp_path / "play.yml"
    write_yaml(
        playbook,
        [
            {
                "name": "Check dashboard hostname fallbacks",
                "hosts": "localhost",
                "gather_facts": False,
                "vars_files": [str(tmp_path / "saved.yml")],
                "vars": {"grafana_upload_dashboards_work_items": ["dashboard"]},
                "tasks": selected,
            }
        ],
    )
    result = run_playbook(tmp_path, playbook, env, {})
    assert result.returncode == 0, result.stdout + result.stderr
    assert output.read_text(encoding="utf-8").strip() == expected
