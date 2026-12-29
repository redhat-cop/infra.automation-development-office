"""Check, and only when authorized create, GitLab S3 buckets with stdlib only."""
from __future__ import annotations

import hashlib
import hmac
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret: str, datestamp: str, region: str) -> bytes:
    k_date = _sign(f"AWS4{secret}".encode("utf-8"), datestamp)
    k_region = hmac.new(k_date, region.encode("utf-8"), hashlib.sha256).digest()
    k_service = hmac.new(k_region, b"s3", hashlib.sha256).digest()
    return hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()


def _target(endpoint, bucket, path_style=True):
    """Return (scheme, host, path) for path-style or virtual-hosted addressing."""
    parsed = urllib.parse.urlparse(endpoint)
    scheme = parsed.scheme or "http"
    if path_style:
        return scheme, parsed.netloc, f"/{bucket}"
    return scheme, f"{bucket}.{parsed.netloc}", "/"


def _create_body(region):
    if region == "us-east-1":
        return b""
    return (
        '<CreateBucketConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f"<LocationConstraint>{region}</LocationConstraint>"
        "</CreateBucketConfiguration>"
    ).encode("utf-8")


def _request(method, endpoint, bucket, access, secret, region, verify, path_style=True):
    scheme, host, path = _target(endpoint, bucket, path_style)
    payload = _create_body(region) if method == "PUT" else b""
    now = datetime.now(timezone.utc)
    amzdate = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()
    canonical_headers = (
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amzdate}\n"
    )
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = (
        f"{method}\n{path}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
    )
    scope = f"{datestamp}/{region}/s3/aws4_request"
    string_to_sign = (
        "AWS4-HMAC-SHA256\n"
        f"{amzdate}\n{scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )
    signature = hmac.new(
        _signing_key(secret, datestamp, region),
        string_to_sign.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    headers = {
        "Host": host,
        "X-Amz-Date": amzdate,
        "X-Amz-Content-Sha256": payload_hash,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={access}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }
    url = f"{scheme}://{host}{path}"
    ctx = ssl.create_default_context() if verify else ssl._create_unverified_context()
    ca_cert = os.environ.get("S3_CA_CERT", "").strip()
    if verify and ca_cert:
        # Added to the system trust store, as GitLab does with custom CAs.
        ctx.load_verify_locations(cadata=ca_cert)
    req = urllib.request.Request(url, method=method, headers=headers, data=payload or None)
    try:
        with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read()


def ensure_bucket(endpoint, bucket, access, secret, region, verify, create, path_style=True):
    args = (endpoint, bucket, access, secret, region, verify, path_style)
    code, _body = _request("HEAD", *args)
    if code in (200, 204):
        print(f"bucket {bucket} exists")
        return 0
    if code != 404:
        print(
            f"bucket {bucket} is not accessible (HTTP {code}). "
            "Check the keys, permissions, region, and addressing style.",
            file=sys.stderr,
        )
        return 1
    if not create:
        print(f"bucket {bucket} is missing and bucket creation is not authorized", file=sys.stderr)
        return 1
    code, _body = _request("PUT", *args)
    if code == 409:
        # Accept a conflict only when this account can now reach the bucket.
        code, _body = _request("HEAD", *args)
    if code in (200, 201, 204):
        print(f"bucket {bucket} ready ({code})")
        return 0
    print(f"failed to ensure bucket {bucket}: HTTP {code}", file=sys.stderr)
    return 1


def main() -> int:
    access = os.environ["S3_ACCESS_KEY"]
    secret = os.environ["S3_SECRET_KEY"]
    endpoint = os.environ["S3_ENDPOINT"].rstrip("/")
    region = os.environ.get("S3_REGION", "us-east-1")
    verify = os.environ.get("S3_TLS_VERIFY", "true").lower() not in {"0", "false", "no"}
    path_style = os.environ.get("S3_PATH_STYLE", "true").lower() not in {"0", "false", "no"}
    create = os.environ.get("S3_CREATE_BUCKETS", "false").lower() in {"1", "true", "yes"}
    buckets = [item.strip() for item in os.environ.get("S3_BUCKETS", "").split(",") if item.strip()]
    if not buckets:
        print("S3_BUCKETS is empty", file=sys.stderr)
        return 1
    status = 0
    for bucket in buckets:
        try:
            result = ensure_bucket(
                endpoint, bucket, access, secret, region, verify, create, path_style
            )
        except OSError as exc:
            print(f"cannot reach {endpoint}: {exc}", file=sys.stderr)
            return 1
        status = max(status, result)
    return status


if __name__ == "__main__":
    sys.exit(main())
