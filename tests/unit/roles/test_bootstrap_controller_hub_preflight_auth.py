"""Preflight Hub publish auth must match the working ADO publish path.

Basic auth must initialize headers to {} (never omit via set_fact). Token auth
must set Authorization. Downstream uri consumers must default unused auth vars.
Host-side static + logic checks only — not live Hub validation.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PREFLIGHT = ROOT / "roles/bootstrap_controller/tasks/publish_preflight_collections_to_hub.yml"
ONE = ROOT / "roles/bootstrap_controller/tasks/publish_one_preflight_collection.yml"
ADO = ROOT / "roles/bootstrap_controller/tasks/apply_aap_25_plus.yml"
EE = ROOT / "roles/bootstrap_controller/tasks/push_hub_ee.yml"


def _resolve_preflight_auth(
    *,
    use_basic: bool,
    ah_token: str = "",
    oauth: str = "",
    username: str = "admin",
    password: str = "secret",
) -> dict:
    """Mirror publish_preflight Resolve Hub URI token + URI headers set_fact."""
    # Token resolution skips ah_token when basic is forced; may still fall back to oauth.
    uri_token = (
        ah_token
        if (not use_basic and len(ah_token) > 0)
        else (oauth if len(oauth) > 0 else "")
    )
    force_basic = use_basic or (len(uri_token) == 0)
    if use_basic or len(uri_token) == 0:
        headers: dict = {}
        user = username
        pwd = password
    else:
        headers = {"Authorization": f"Token {uri_token}"}
        user = ""
        pwd = ""
    return {
        "uri_token": uri_token,
        "force_basic": force_basic,
        "headers": headers,
        "user": user,
        "password": pwd,
    }


def test_preflight_auth_init_never_omits_headers() -> None:
    text = PREFLIGHT.read_text(encoding="utf-8")
    assert "Never set headers to omit" in text
    assert "else omit" not in text.split("bootstrap_controller_hub_pub_uri_headers:", 1)[1].split(
        "bootstrap_controller_hub_pub_uri_user:", 1
    )[0]
    assert "{}" in text.split("bootstrap_controller_hub_pub_uri_headers:", 1)[1].split(
        "bootstrap_controller_hub_pub_uri_user:", 1
    )[0]


def test_ado_publish_path_still_uses_empty_headers_for_basic() -> None:
    text = ADO.read_text(encoding="utf-8")
    assert "Never set headers to omit" in text
    assert "bootstrap_controller_hub_uri_headers | default({})" in text


def test_uri_consumers_default_auth_vars() -> None:
    for path in (PREFLIGHT, ONE):
        text = path.read_text(encoding="utf-8")
        bare = 'headers: "{{ bootstrap_controller_hub_pub_uri_headers }}"'
        assert bare not in text, f"{path.name} still has bare headers without default({{}})"
        assert "bootstrap_controller_hub_pub_uri_headers | default({})" in text
        assert "bootstrap_controller_hub_pub_uri_user | default('')" in text
        assert "bootstrap_controller_hub_pub_uri_password | default('')" in text
        assert "bootstrap_controller_hub_pub_uri_force_basic | default(false)" in text


def test_basic_auth_matrix() -> None:
    r = _resolve_preflight_auth(use_basic=True, ah_token="", oauth="", username="admin", password="x")
    assert r["force_basic"] is True
    assert r["headers"] == {}
    assert r["user"] == "admin"
    assert r["password"] == "x"
    # Token present but basic forced: still empty headers + force_basic
    r2 = _resolve_preflight_auth(use_basic=True, ah_token="tok", oauth="")
    assert r2["force_basic"] is True
    assert r2["headers"] == {}


def test_token_auth_matrix() -> None:
    r = _resolve_preflight_auth(use_basic=False, ah_token="hub-token", oauth="oauth")
    assert r["force_basic"] is False
    assert r["headers"] == {"Authorization": "Token hub-token"}
    assert r["user"] == ""
    assert r["password"] == ""
    # Fall back to oauth when ah_token empty
    r2 = _resolve_preflight_auth(use_basic=False, ah_token="", oauth="oauth-tok")
    assert r2["force_basic"] is False
    assert r2["headers"] == {"Authorization": "Token oauth-tok"}


def test_no_credentials_forces_basic_with_empty_headers() -> None:
    r = _resolve_preflight_auth(use_basic=False, ah_token="", oauth="")
    assert r["force_basic"] is True
    assert r["headers"] == {}
    assert isinstance(r["headers"], dict)


def test_headers_always_defined_dict_never_none() -> None:
    cases = [
        dict(use_basic=True, ah_token="", oauth=""),
        dict(use_basic=True, ah_token="t", oauth=""),
        dict(use_basic=False, ah_token="t", oauth=""),
        dict(use_basic=False, ah_token="", oauth="o"),
        dict(use_basic=False, ah_token="", oauth=""),
        dict(use_basic=False, ah_token="t", oauth="o"),
    ]
    for kwargs in cases:
        r = _resolve_preflight_auth(**kwargs)
        assert r["headers"] is not None
        assert isinstance(r["headers"], dict)
        # Simulate uri: headers={{ ... | default({}) }}
        headers = r["headers"] if r["headers"] is not None else {}
        assert isinstance(headers, dict)


def test_force_update_and_partial_rerun_do_not_change_auth_contract() -> None:
    """Force / skip paths share the same auth facts; only publish decisions differ."""
    text = ONE.read_text(encoding="utf-8")
    assert "__hub_pub_force" in text
    assert "bootstrap_controller_hub_pub_uri_headers | default({})" in text
    # Existing version skip still uses the same auth defaults when probing Hub
    assert "already exists" in text.lower() or "Skipping" in text


def test_ee_disconnected_docker_archive_readiness() -> None:
    text = EE.read_text(encoding="utf-8")
    assert "docker-archive:/opt/ado-ee/ado-ee.docker.tar" in text
    assert "ADO_EE_DOCKER_ARCHIVE" in text
    assert "bootstrap_controller_hub_ee_baked_archive" in text
    assert "Prefer baked docker-archive" in text
    assert "skopeo" in text
    # Source transport resolution covers docker-archive
    assert "docker-archive:" in text
    # No obvious uri headers omit pattern in EE push (uses registry creds env)
    assert "hub_pub_uri_headers" not in text


def test_operation_isolation_markers_present() -> None:
    """Focused Hub ops: ADO vs preflight vs EE use distinct task files / facts."""
    ado = ADO.read_text(encoding="utf-8")
    pre = PREFLIGHT.read_text(encoding="utf-8")
    ee = EE.read_text(encoding="utf-8")
    assert "bootstrap_controller_hub_publish_ado_collection" in ado
    assert "bootstrap_controller_hub_uri_headers" in ado
    assert "bootstrap_controller_hub_pub_uri_headers" in pre
    assert "bootstrap_controller_hub_ee_source" in ee
    # Distinct fact namespaces — unused ADO headers must not be required by preflight
    assert "bootstrap_controller_hub_uri_headers" not in pre
    assert "bootstrap_controller_hub_pub_uri_headers" not in ado
