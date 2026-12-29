"""S3 certificate verification and custom CA trust for GitLab."""

import importlib.util
import shutil
import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
import yaml

HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


base = load("base", HERE / "test_gitlab_password_postgres.py")
gl = base.gl
S3 = {"endpoint": "https://s3.example.test", "access_key": "a", "secret_key": "s"}


def make_ca(directory):
    if not shutil.which("openssl"):
        pytest.skip("openssl is not installed")
    key, cert = directory / "key.pem", directory / "ca.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert),
                    "-days", "2", "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,digitalSignature"],
                   check=True, capture_output=True)
    return key, cert


@pytest.fixture(scope="module")
def ca(tmp_path_factory):
    return make_ca(tmp_path_factory.mktemp("ca"))


def docs(**extra):
    result = gl.gitlab_resolve_object_storage({**S3, **extra})
    assert result["ok"], result["reason"]
    out = gl.gitlab_object_storage_secrets(result)
    return result, yaml.safe_load(out["connection"]), yaml.safe_load(out["registry"])["s3"], out["backup"]


@pytest.mark.parametrize("chart", ["9.11.4", "10.7.0"])
def test_verification_is_on_by_default(chart):
    result, _, registry, backup = docs(chart_version=chart)
    assert result["tls_verify"] and "skipverify" not in registry and "check_ssl_certificate" not in backup
    assert "Skipping" not in result["reason"]


@pytest.mark.parametrize("chart", ["9.11.4", "10.7.0"])
def test_skip_applies_where_supported_and_explains_the_limit(chart):
    result, rails, registry, backup = docs(chart_version=chart, tls_verify=False)
    assert registry["skipverify"] is True and registry["regionendpoint"] == S3["endpoint"]
    assert "check_ssl_certificate = False" in backup and "use_https = True" in backup
    assert rails["endpoint"] == S3["endpoint"] and "connection_options" not in rails
    assert "still verifies" in result["reason"] and "gitlab_install_object_storage_ca_cert" in result["reason"]


def test_custom_ca_is_validated(ca):
    pem = ca[1].read_text()
    result, *_ = docs(ca_cert=pem)
    assert result["write_ca"] and "custom S3 CA" in result["reason"]
    kept, *_ = docs(installed_ca_cert=pem)
    assert kept["ca_cert"] == pem.strip() and not kept["write_ca"]
    for bad in ("nope", "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----", pem + ca[0].read_text()):
        assert not gl.gitlab_resolve_object_storage({**S3, "ca_cert": bad})["ok"]


def test_custom_ca_is_independent_and_preserved():
    plain = base.build("10.7.0")
    cr = base.build("10.7.0", s3_ca=True)
    assert base.values(cr)["certificates"] == {
        "customCAs": [{"configMap": "gitlab-s3-ca", "keys": ["s3-ca.crt"]}]}
    assert base.values(cr)["ingress"] == base.values(plain)["ingress"]
    assert base.build("10.7.0", existing_cr=cr, s3_ca=True) == cr
    assert base.build("10.7.0", existing_cr=cr) == cr


@pytest.mark.parametrize("chart", base.CHARTS)
def test_rendered_chart_trusts_the_ca(chart, tmp_path):
    _, text = base.render(chart, base.build(chart, s3_ca=True), tmp_path)
    users = {doc["metadata"]["name"] for doc in yaml.safe_load_all(text)
             if doc and doc["kind"] == "Deployment" and "gitlab-s3-ca" in yaml.safe_dump(doc)}
    for part in ("webservice", "sidekiq", "registry", "toolbox"):
        assert any(part in name for name in users), (part, users)


def test_bucket_check_trusts_the_ca(ca, monkeypatch):
    helper = load("buckets", base.ROOT / "roles/gitlab_install/files/ensure_gitlab_buckets.py")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.send_response(200)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(ca[1], ca[0])
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    for name, value in {"S3_ACCESS_KEY": "a", "S3_SECRET_KEY": "s", "S3_BUCKETS": "b",
                        "S3_ENDPOINT": f"https://127.0.0.1:{server.server_address[1]}"}.items():
        monkeypatch.setenv(name, value)
    try:
        assert helper.main() == 1
        monkeypatch.setenv("S3_TLS_VERIFY", "false")
        assert helper.main() == 0
        monkeypatch.setenv("S3_TLS_VERIFY", "true")
        monkeypatch.setenv("S3_CA_CERT", ca[1].read_text())
        assert helper.main() == 0
    finally:
        server.shutdown()
