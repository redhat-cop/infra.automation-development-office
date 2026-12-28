"""Hub namespace routing, rh-certified dest, and disconnected redhat create.

Static checks of the Hub publish manifest, dest-repo-only skip / copy-into
validated path, optional reserved-namespace handling, kubernetes.core and
ansible.eda availability, and unpinned generated Controller requirements.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = (
    ROOT / "roles/bootstrap_generate_playbook_repo/files/preflight_hub_collections.yml"
)
PUBLISH_ONE = ROOT / "roles/bootstrap_controller/tasks/publish_one_preflight_collection.yml"
PUBLISH_ALL = ROOT / "roles/bootstrap_controller/tasks/publish_preflight_collections_to_hub.yml"
DEFAULTS = ROOT / "roles/bootstrap_controller/defaults/main.yml"
REQUIREMENTS_J2 = (
    ROOT / "roles/bootstrap_generate_playbook_repo/templates/requirements.yml.j2"
)


def collections_by_name():
    data = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    rows = data["collections"]
    return {row["name"]: row for row in rows}


def test_kubernetes_core_and_ansible_eda_are_on_the_manifest() -> None:
    by_name = collections_by_name()
    for name in ("kubernetes.core", "ansible.eda"):
        row = by_name[name]
        assert row["hub_publish"] is True
        assert row["controller_requirements"] is True
        assert row.get("hub_publish_repository", "validated") != "rh-certified"
        assert row["namespace"] != "redhat"


def test_redhat_collections_route_to_rh_certified_and_allow_create() -> None:
    by_name = collections_by_name()
    redhat = [row for name, row in by_name.items() if name.startswith("redhat.")]
    assert len(redhat) == 4, "expected four redhat.* collections on the Hub manifest"
    for row in redhat:
        assert row["namespace"] == "redhat"
        assert row["hub_publish_repository"] == "rh-certified"
        assert row["hub_publish"] is True
    text = MANIFEST.read_text(encoding="utf-8")
    assert "create ``redhat`` namespace when missing" in text or "including ``redhat``" in text
    assert "never create the reserved" not in text


def test_reserved_namespaces_default_empty_for_disconnected() -> None:
    text = DEFAULTS.read_text(encoding="utf-8")
    assert "bootstrap_controller_hub_reserved_namespaces: []" in text


def test_publish_creates_missing_namespace_unless_reserved() -> None:
    text = PUBLISH_ONE.read_text(encoding="utf-8")
    assert "hub_pub_reset_iteration_facts.yml" in text
    assert "bootstrap_controller_hub_pub_reserved_namespace" in text
    assert "Block create when namespace is operator-reserved" in text
    assert "Abort when namespace remains unavailable" in text
    start = text.index("- name: Publish preflight collection | Ensure Hub namespace exists")
    end = text.index("- name:", start + len("- name:"))
    ensure = text[start:end]
    assert "not (bootstrap_controller_hub_pub_reserved_namespace | bool)" in ensure
    assert "failed_when: false" in ensure


def test_upload_gated_on_should_publish_and_via_staging() -> None:
    text = PUBLISH_ONE.read_text(encoding="utf-8")
    upload = text[
        text.index("Upload to staging (no wait") : text.index(
            "Resolve pulp href for collection version"
        )
    ]
    assert "bootstrap_controller_hub_pub_should_publish | bool" in upload
    assert "bootstrap_controller_hub_pub_via_staging | default(false) | bool" in upload


def test_incomplete_phase_fails_when_collections_unavailable() -> None:
    text = PUBLISH_ALL.read_text(encoding="utf-8")
    assert "Init per-collection outcome ledger" in text
    assert "Fail when selected collections remain unavailable" in text
    assert "skipped_prerequisite" in text
    assert "bootstrap_controller_hub_preflight_publish_incomplete" in text


def test_already_present_is_destination_repo_only() -> None:
    text = PUBLISH_ONE.read_text(encoding="utf-8")
    assert "Only the destination repo counts" in text
    decide = text[
        text.index("Decide whether already present") : text.index(
            "Decide whether to attempt publish"
        )
    ]
    assert "equalto" in decide
    assert "bootstrap_controller_hub_pub_dest_repo_name | default('validated')" in decide
    assert "Presence on published/rh-certified must" in text


def test_copy_into_validated_from_other_repo() -> None:
    text = PUBLISH_ONE.read_text(encoding="utf-8")
    assert "bootstrap_controller_hub_pub_via_cross_repo_copy" in text
    assert "Copy from alternate Hub repo into destination" in text
    assert "copy_collection_version/" in text
    assert "will copy/promote" in text


def test_generated_hub_requirements_are_unpinned() -> None:
    text = REQUIREMENTS_J2.read_text(encoding="utf-8")
    assert "Do not pin versions here" in text
    assert "- name: {{ item.name }}" in text
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("version:") or stripped.startswith("- version:"):
            raise AssertionError(
                f"Hub requirements template must not pin versions: {stripped}"
            )
