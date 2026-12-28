"""GitLab chart discovery uses the cluster API and the shared install role."""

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

ROOT = Path(__file__).resolve().parents[3]
TASKS = ROOT / "roles/gitlab_install/tasks/resolve-gitlab-chart-version.yml"
INSTALL = ROOT / "roles/gitlab_install/tasks/install-gitlab-operator.yml"
PLAYBOOK = ROOT / "roles/bootstrap_generate_playbook_repo/files/playbooks/gitlab/ado-deploy-and-configure-bootstrap.yml"
ANSIBLE = shutil.which("ansible-playbook")

pytestmark = pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")

SUPPORTED = "10.7.0, 10.6.5, 10.5.13"


def test_chart_resolution_runs_before_dependencies():
    text = INSTALL.read_text(encoding="utf-8")
    resolve_at = text.index("resolve-gitlab-chart-version.yml")
    deps_at = text.index("install-gitlab-external-deps.yml")
    cr_at = text.index("Deploy GitLab Custom Resource")
    assert resolve_at < deps_at < cr_at
    playbook = PLAYBOOK.read_text(encoding="utf-8")
    assert "default('auto')" in playbook
    assert "10.3.2" not in playbook
    tasks = TASKS.read_text(encoding="utf-8")
    assert "dryRun=All" in tasks
    assert "gitlab_chart_supported_versions" in tasks


class Cluster(BaseHTTPRequestHandler):
    scenario = "fresh"

    def log_message(self, *args):
        pass

    def _send(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/version":
            self._send(200, {"major": "1", "minor": "28", "gitVersion": "v1.28.0"})
            return
        if path == "/api":
            self._send(200, {"kind": "APIVersions", "versions": ["v1"]})
            return
        if path == "/api/v1":
            self._send(200, {"kind": "APIResourceList", "groupVersion": "v1", "resources": []})
            return
        if path == "/apis":
            self._send(200, {
                "kind": "APIGroupList",
                "groups": [
                    {
                        "name": "apps.gitlab.com",
                        "versions": [{"groupVersion": "apps.gitlab.com/v1beta1", "version": "v1beta1"}],
                        "preferredVersion": {"groupVersion": "apps.gitlab.com/v1beta1", "version": "v1beta1"},
                    },
                    {
                        "name": "operators.coreos.com",
                        "versions": [{"groupVersion": "operators.coreos.com/v1alpha1", "version": "v1alpha1"}],
                        "preferredVersion": {"groupVersion": "operators.coreos.com/v1alpha1", "version": "v1alpha1"},
                    },
                ],
            })
            return
        if path == "/apis/apps.gitlab.com/v1beta1":
            self._send(200, {
                "kind": "APIResourceList",
                "apiVersion": "v1",
                "groupVersion": "apps.gitlab.com/v1beta1",
                "resources": [{
                    "name": "gitlabs",
                    "singularName": "gitlab",
                    "namespaced": True,
                    "kind": "GitLab",
                    "verbs": ["get", "list", "create"],
                }],
            })
            return
        if path == "/apis/operators.coreos.com/v1alpha1":
            self._send(200, {
                "kind": "APIResourceList",
                "apiVersion": "v1",
                "groupVersion": "operators.coreos.com/v1alpha1",
                "resources": [{
                    "name": "clusterserviceversions",
                    "singularName": "clusterserviceversion",
                    "namespaced": True,
                    "kind": "ClusterServiceVersion",
                    "verbs": ["get", "list"],
                }],
            })
            return
        gitlab_cr = {
            "apiVersion": "apps.gitlab.com/v1beta1",
            "kind": "GitLab",
            "metadata": {"name": "gitlab", "namespace": "gitlab-system"},
            "spec": {"chart": {"version": "10.6.5"}},
        }
        path = self.path.split("?", 1)[0]
        if path.endswith("/gitlabs/gitlab"):
            if self.scenario == "existing":
                self._send(200, gitlab_cr)
            else:
                self._send(404, {"kind": "Status", "status": "Failure", "reason": "NotFound", "code": 404})
            return
        if path.endswith("/gitlabs"):
            items = [gitlab_cr] if self.scenario == "existing" else []
            self._send(200, {
                "apiVersion": "apps.gitlab.com/v1beta1",
                "kind": "GitLabList",
                "items": items,
                "metadata": {},
            })
            return
        if path.endswith("/clusterserviceversions"):
            if self.scenario == "no-operator":
                self._send(200, {"apiVersion": "operators.coreos.com/v1alpha1", "kind": "ClusterServiceVersionList", "items": []})
            else:
                self._send(200, {
                    "apiVersion": "operators.coreos.com/v1alpha1",
                    "kind": "ClusterServiceVersionList",
                    "items": [{
                        "metadata": {"name": "gitlab-operator-kubernetes.v3.7.0", "namespace": "gitlab-system"},
                        "spec": {"version": "3.7.0"},
                    }],
                })
            return
        if "/gitlabs" in path or "/clusterserviceversions" in path:
            self._send(200, {"kind": "List", "items": [], "metadata": {}})
            return
        self._send(404, {"kind": "Status", "reason": "NotFound", "code": 404})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        if "dryRun=All" not in self.path:
            self._send(500, {"message": "chart discovery must use a dry run"})
            return
        if self.scenario == "discovery-failure":
            self._send(500, {"message": "webhook unavailable"})
            return
        body = json.loads(raw.decode() or "{}")
        version = (((body.get("spec") or {}).get("chart") or {}).get("version")) or ""
        if version in {"10.7.0", "10.6.5", "10.5.13"}:
            self._send(201, body)
            return
        self._send(422, {
            "kind": "Status",
            "status": "Failure",
            "message": (
                f'chart version {version} not supported; please use one of the following: {SUPPORTED}'
            ),
            "reason": "Invalid",
            "code": 422,
        })


@pytest.fixture
def cluster(tmp_path: Path):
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
    server = ThreadingHTTPServer(("127.0.0.1", 0), Cluster)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert), str(key))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"https://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def run_resolve(tmp_path: Path, api: str, requested: str, scenario: str):
    Cluster.scenario = scenario
    collections = tmp_path / "collections"
    dest = collections / "ansible_collections/infra/automation_development_office"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.symlink_to(ROOT, target_is_directory=True)
    playbook = tmp_path / "resolve.yml"
    playbook.write_text(
        "\n".join([
            "- hosts: localhost",
            "  gather_facts: false",
            "  vars:",
            "    name_space: gitlab-system",
            f"    gitlab_install_chart_version: {requested}",
            "    gitlab_install_validate_certs: false",
            "    gitlab_install_hostname: gitlab.apps.example.test",
            f"    host: {api}",
            "    token: test-token",
            "  tasks:",
            "    - ansible.builtin.import_tasks: " + str(TASKS),
            "    - ansible.builtin.debug:",
            "        msg: \"{{ gitlab_install_chart_version }}\"",
            "",
        ]),
        encoding="utf-8",
    )
    env = os.environ.copy()
    existing = env.get("ANSIBLE_COLLECTIONS_PATH", "")
    env.update({
        "ANSIBLE_COLLECTIONS_PATH": os.pathsep.join(
            part for part in [str(collections), existing] if part
        ),
        "ANSIBLE_LOCAL_TEMP": str(tmp_path / "ansible-local"),
        "ANSIBLE_RETRY_FILES_ENABLED": "0",
        "ANSIBLE_NOCOLOR": "1",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
        "KUBECONFIG": str(tmp_path / "missing-kubeconfig"),
        "K8S_AUTH_HOST": "",
        "K8S_AUTH_API_KEY": "",
    })
    return subprocess.run(
        [ANSIBLE, "-i", "localhost,", "-c", "local", str(playbook)],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize(
    ("scenario", "requested", "expected"),
    [
        ("fresh", "auto", "10.7.0"),
        ("fresh", "10.6.5", "10.6.5"),
        ("existing", "auto", "10.6.5"),
        ("no-operator", "auto", "10.7.0"),
    ],
)
def test_resolve_chart_version(tmp_path: Path, cluster, scenario, requested, expected):
    result = run_resolve(tmp_path, cluster, requested, scenario)
    assert result.returncode == 0, result.stdout + result.stderr
    assert expected in result.stdout


@pytest.mark.parametrize(
    ("scenario", "requested", "needle"),
    [
        ("fresh", "10.3.2", "10.3.2"),
        ("discovery-failure", "auto", "does not guess"),
        ("existing", "10.7.0", "10.6.5"),
    ],
)
def test_resolve_chart_version_failures(tmp_path: Path, cluster, scenario, requested, needle):
    result = run_resolve(tmp_path, cluster, requested, scenario)
    assert result.returncode != 0, result.stdout + result.stderr
    assert needle in (result.stdout + result.stderr)
