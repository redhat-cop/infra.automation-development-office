"""CA discovery must report OpenShift auth failures instead of a TLS miss."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TRUST = ROOT / "roles/ocp_oidc_auth/tasks/resolve_keycloak_trust.yml"
CLASSIFY = ROOT / "roles/ocp_oidc_auth/tasks/classify_openshift_discovery.yml"
PLAYBOOK = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/openshift"
    / "ado-configure-oauth-with-rhbk-bootstrap.yml"
)
ROLE = ROOT / "roles/ocp_oidc_auth/tasks/main.yml"


def test_ca_discovery_classifies_auth_and_permission_failures() -> None:
    classify = CLASSIFY.read_text(encoding="utf-8")
    trust = TRUST.read_text(encoding="utf-8")
    assert "HTTP 401" in classify
    assert "invalid or expired" in classify
    assert "HTTP 403" in classify
    assert "do not have permission" in classify
    assert "was not found on the cluster" in classify
    assert "did not provide a usable" in classify
    assert "CA bundle" in classify
    assert "TLS verification was not disabled" in classify
    assert "classify_openshift_discovery.yml" in trust
    assert trust.count("failed_when: false") >= 4
    assert "uncheck" not in classify
    assert "skip_tls" not in classify


def test_oauth_runtime_prefers_explicit_oauth_realm_when_oauth_owns_connection() -> None:
    playbook = PLAYBOOK.read_text(encoding="utf-8")
    role = ROLE.read_text(encoding="utf-8")
    assert "ocp_oidc_auth_owns_connection" in playbook
    assert "ocp_oidc_auth_rhbk_realm" in playbook
    assert "ocp_oidc_auth_owns_connection" in role
    start = role.index("Normalize OIDC inputs from RHBK form vars")
    block = role[start : role.index("\n- name:", start)]
    assert "ocp_oidc_auth_owns_connection" in block
    # Explicit OAuth realm is considered before the inherited / default rhbk_realm.
    assert block.index("ocp_oidc_auth_owns_connection") < block.index("rhbk_realm | default")
