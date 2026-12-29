"""GitLab bucket helper creates buckets only when authorized."""

from __future__ import annotations

import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "roles/gitlab_install/files/ensure_gitlab_buckets.py"


def load():
    spec = importlib.util.spec_from_file_location("ensure_gitlab_buckets", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Storage(BaseHTTPRequestHandler):
    buckets = set()

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        bucket = self.path.strip("/")
        self.send_response(200 if bucket in self.buckets else 404)
        self.end_headers()

    def do_PUT(self):
        bucket = self.path.strip("/")
        self.buckets.add(bucket)
        self.send_response(200)
        self.end_headers()


def serve():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Storage)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_missing_bucket_requires_authorization():
    helper = load()
    Storage.buckets = set()
    server = serve()
    endpoint = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        denied = helper.ensure_bucket(endpoint, "gitlab-artifacts", "access", "secret", "us-east-1", False, False)
        allowed = helper.ensure_bucket(endpoint, "gitlab-artifacts", "access", "secret", "us-east-1", False, True)
        exists = helper.ensure_bucket(endpoint, "gitlab-artifacts", "access", "secret", "us-east-1", False, False)
    finally:
        server.shutdown()
    assert denied == 1
    assert allowed == 0
    assert exists == 0


def test_denied_bucket_is_never_created(monkeypatch):
    helper = load()
    calls = []

    def fake(method, *_args):
        calls.append(method)
        return 403, b""

    monkeypatch.setattr(helper, "_request", fake)
    assert helper.ensure_bucket("https://s3.example.test", "b-1", "a", "s", "us-east-1", True, True) == 1
    assert calls == ["HEAD"]


def test_addressing_and_region_for_creation():
    helper = load()
    assert helper._target("https://s3.example.test", "lfs", True) == ("https", "s3.example.test", "/lfs")
    assert helper._target("https://s3.example.test", "lfs", False) == ("https", "lfs.s3.example.test", "/")
    assert helper._create_body("us-east-1") == b""
    assert b"<LocationConstraint>eu-west-1</LocationConstraint>" in helper._create_body("eu-west-1")
