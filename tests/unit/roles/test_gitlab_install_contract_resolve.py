"""Resolve the GitLab install contract against a fake OpenShift API."""

from __future__ import annotations

import base64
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
TASKS = ROOT / "roles/gitlab_install/tasks/resolve-gitlab-install-contract.yml"
ANSIBLE = shutil.which("ansible-playbook")
ANSIBLE_VERSIONS = [
    ANSIBLE,
    "/tmp/ado-ansible-216/bin/ansible-playbook",
    "/tmp/ado-ansible-2217/bin/ansible-playbook",
]
pytestmark = pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")

S3_VARS = (
    "    gitlab_install_object_storage_endpoint: https://s3.example.test\n"
    "    gitlab_install_object_storage_access_key: test-access\n"
    "    gitlab_install_object_storage_secret_key: test-s3-secret"
)


def b64(text):
    return base64.b64encode(text.encode()).decode()


CRD = {
    "apiVersion": "apiextensions.k8s.io/v1",
    "kind": "CustomResourceDefinition",
    "metadata": {"name": "gitlabs.apps.gitlab.com"},
    "spec": {
        "versions": [
            {
                "name": "v1beta1",
                "schema": {
                    "openAPIV3Schema": {
                        "properties": {"spec": {"properties": {"chart": {}}}}
                    }
                },
            }
        ]
    },
}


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
        if path in {"/version", "/api", "/api/v1", "/apis"}:
            if path == "/version":
                self._send(200, {"major": "1", "minor": "28", "gitVersion": "v1.28.0"})
            elif path == "/api":
                self._send(200, {"kind": "APIVersions", "versions": ["v1"]})
            elif path == "/api/v1":
                self._send(200, {"kind": "APIResourceList", "groupVersion": "v1", "resources": []})
            else:
                self._send(200, {
                    "kind": "APIGroupList",
                    "groups": [
                        {
                            "name": "apps.gitlab.com",
                            "versions": [{"groupVersion": "apps.gitlab.com/v1beta1", "version": "v1beta1"}],
                            "preferredVersion": {"groupVersion": "apps.gitlab.com/v1beta1", "version": "v1beta1"},
                        },
                        {
                            "name": "storage.k8s.io",
                            "versions": [{"groupVersion": "storage.k8s.io/v1", "version": "v1"}],
                            "preferredVersion": {"groupVersion": "storage.k8s.io/v1", "version": "v1"},
                        },
                        {
                            "name": "apps",
                            "versions": [{"groupVersion": "apps/v1", "version": "v1"}],
                            "preferredVersion": {"groupVersion": "apps/v1", "version": "v1"},
                        },
                    ],
                })
            return
        if path == "/apis/storage.k8s.io/v1":
            self._send(200, {
                "kind": "APIResourceList",
                "groupVersion": "storage.k8s.io/v1",
                "resources": [{
                    "name": "storageclasses",
                    "kind": "StorageClass",
                    "namespaced": False,
                    "verbs": ["get", "list"],
                }],
            })
            return
        if path == "/apis/apps/v1":
            self._send(200, {
                "kind": "APIResourceList",
                "groupVersion": "apps/v1",
                "resources": [{
                    "name": "deployments",
                    "kind": "Deployment",
                    "namespaced": True,
                    "verbs": ["get", "list"],
                }],
            })
            return
        if path.endswith("/customresourcedefinitions/gitlabs.apps.gitlab.com"):
            self._send(200, CRD)
            return
        if path.endswith("/gitlabs/gitlab"):
            if self.scenario == "existing":
                self._send(200, {
                    "apiVersion": "apps.gitlab.com/v1beta1",
                    "kind": "GitLab",
                    "metadata": {"name": "gitlab"},
                    "spec": {
                        "chart": {
                            "version": "10.6.5",
                            "values": {
                                "global": {
                                    "storageClass": "ocs-storagecluster-ceph-rbd",
                                    "psql": {"host": "gitlab-postgresql"},
                                    "redis": {"host": "gitlab-redis"},
                                    "appConfig": {"object_store": {
                                        "enabled": True,
                                        "connection": {"secret": "gitlab-object-storage", "key": "connection"},
                                    }},
                                }
                            },
                        }
                    },
                })
                return
            self._send(404, {"kind": "Status", "code": 404})
            return
        if path.endswith("/secrets/gitlab-object-storage") and self.scenario == "existing":
            connection = (
                "provider: AWS\naws_access_key_id: old\naws_secret_access_key: old-s3-secret\n"
                "endpoint: http://gitlab-object-storage:9000\n"
            )
            self._send(200, {"kind": "Secret", "data": {"connection": b64(connection)}})
            return
        if path.endswith("/storageclasses") or path.endswith("/storageclasses/"):
            provisioner = "nfs.csi.k8s.io" if self.scenario == "nfs" else "openshift-storage.rbd.csi.ceph.com"
            self._send(200, {
                "kind": "StorageClassList",
                "items": [
                    {
                        "metadata": {
                            "name": "cluster-default",
                            "annotations": {
                                "storageclass.kubernetes.io/is-default-class": "true"
                            },
                        },
                        "provisioner": provisioner,
                    }
                ],
            })
            return
        self._send(404, {"kind": "Status", "code": 404, "path": path})


@pytest.fixture
def cluster(tmp_path: Path):
    key = tmp_path / "tls.key"
    cert = tmp_path / "tls.crt"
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


def run_contract(tmp_path: Path, api: str, scenario: str, extra_vars: str, ansible: str = ANSIBLE):
    Cluster.scenario = scenario
    collections = tmp_path / "collections"
    dest = collections / "ansible_collections/infra/automation_development_office"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.symlink_to(ROOT, target_is_directory=True)
    playbook = tmp_path / "contract.yml"
    playbook.write_text(
        "\n".join([
            "- hosts: localhost",
            "  gather_facts: false",
            "  vars:",
            "    name_space: gitlab-system",
            "    gitlab_install_validate_certs: false",
            "    gitlab_install_hostname: gitlab.apps.example.test",
            "    gitlab_install_disconnected: false",
            f"    host: {api}",
            "    token: test-token",
            "    gitlab_install_chart_version: '10.7.0'"
            if "gitlab_install_chart_version:" not in extra_vars
            else "",
            extra_vars,
            "  tasks:",
            "    - ansible.builtin.import_tasks: " + str(TASKS),
            "    - ansible.builtin.debug:",
            "        msg: \"{{ gitlab_install_object_storage_resolution.action }} {{ gitlab_install_storage_class }}\"",
            "",
        ]),
        encoding="utf-8",
    )
    env = os.environ.copy()
    extra_cols = ROOT / ".ansible/collections"
    env.update({
        "ANSIBLE_COLLECTIONS_PATH": os.pathsep.join(
            part for part in [str(collections), str(extra_cols)] if part
        ),
        "ANSIBLE_LOCAL_TEMP": str(tmp_path / "ansible-local"),
        "ANSIBLE_RETRY_FILES_ENABLED": "0",
        "ANSIBLE_NOCOLOR": "1",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
        "KUBECONFIG": str(tmp_path / "missing-kubeconfig"),
        "K8S_AUTH_HOST": api,
        "K8S_AUTH_API_KEY": "test-token",
        "K8S_AUTH_VERIFY_SSL": "no",
    })
    if not ansible or (ansible != ANSIBLE and not Path(ansible).exists()):
        pytest.skip(f"{ansible} is not installed")
    return subprocess.run(
        [ansible, "-i", "localhost,", "-c", "local", str(playbook)],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize("ansible", ANSIBLE_VERSIONS)
def test_new_install_requires_object_storage(tmp_path: Path, cluster, ansible: str):
    result = run_contract(
        tmp_path,
        cluster,
        "fresh",
        "    gitlab_install_storage_class: cluster-default",
        ansible,
    )
    assert result.returncode != 0, result.stdout + result.stderr
    assert "does not replace S3" in (result.stdout + result.stderr)


@pytest.mark.parametrize("ansible", ANSIBLE_VERSIONS)
def test_new_install_accepts_existing_s3(tmp_path: Path, cluster, ansible: str):
    result = run_contract(
        tmp_path,
        cluster,
        "fresh",
        S3_VARS,
        ansible,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "configure" in result.stdout
    assert "test-s3-secret" not in result.stdout
    assert "cluster-default" in result.stdout


@pytest.mark.parametrize("ansible", ANSIBLE_VERSIONS)
def test_existing_install_preserves_legacy_storage(tmp_path: Path, cluster, ansible: str):
    result = run_contract(
        tmp_path,
        cluster,
        "existing",
        "    gitlab_install_chart_version: '10.6.5'",
        ansible,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "preserve" in result.stdout
    assert "old-s3-secret" not in result.stdout
    assert "ocs-storagecluster-ceph-rbd" in result.stdout


def test_existing_install_rejects_chart_upgrade(tmp_path: Path, cluster):
    result = run_contract(
        tmp_path,
        cluster,
        "existing",
        "    gitlab_install_chart_version: '10.7.0'",
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0, combined
    assert "requires a migration" in combined


def test_nfs_storage_class_is_rejected_for_gitaly(tmp_path: Path, cluster):
    result = run_contract(
        tmp_path,
        cluster,
        "nfs",
        S3_VARS,
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0, combined
    assert "POSIX" in combined or "Gitaly" in combined
