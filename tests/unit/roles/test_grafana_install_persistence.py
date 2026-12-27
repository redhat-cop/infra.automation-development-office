"""Grafana Operator persistence, SCC, ingress, and OIDC groups scope."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INSTALL = ROOT / "roles/grafana_install/tasks/install-grafana-operator.yml"
PERSIST = ROOT / "roles/grafana_install/tasks/ensure-grafana-persistence.yml"
MIGRATE = ROOT / "roles/grafana_install/tasks/migrate-grafana-emptydir.yml"
OIDC_GROUPS = ROOT / "roles/grafana_install/tasks/ensure-grafana-oidc-groups-scope.yml"
OIDC_BUILD = ROOT / "roles/grafana_install/tasks/build-grafana-oidc-config.yml"
OIDC_CFG = ROOT / "roles/grafana_install/tasks/configure-grafana-oidc.yml"
EMAIL_CFG = ROOT / "roles/grafana_install/tasks/configure-grafana-email.yml"
PATCH = ROOT / "roles/grafana_install/tasks/patch-grafana-cr-config.yml"
DELETE = ROOT / "roles/grafana_install/tasks/delete-grafana-operator.yml"
DEFAULTS = ROOT / "roles/grafana_install/defaults/main.yml"
WAIT = ROOT / "roles/grafana_install/tasks/wait-grafana-api-ready.yml"


def test_generated_grafana_cr_mounts_pvc_and_omits_ingress_enabled() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    assert "ingress:\n          enabled: true" not in text
    assert "claimName" in text
    assert "grafana-data" in text
    assert "grafana-pvc" in text
    payload = (
        ROOT / "roles/grafana_install/tasks/build-grafana-cr-payload.yml"
    ).read_text(encoding="utf-8")
    assert "type: Recreate" in payload
    assert 'spec: "{{ grafana_install_cr_deployment_spec }}"' in text
    assert "storageClassName: \"{{ grafana_install_effective_storage_class }}\"" in text
    assert "storage: \"{{ grafana_install_effective_storage_size }}\"" in text
    assert "persistentVolumeClaim:" in text
    assert "grafana_install_cr_mount_pvc_now" in text
    assert "Keep an existing emptyDir Grafana data volume" in text
    assert "does not migrate emptyDir data" in text


def test_persistence_reuses_pvc_and_never_deletes_it() -> None:
    text = PERSIST.read_text(encoding="utf-8")
    assert "grafana-pvc" in text
    assert "/var/lib/grafana" in text
    assert "does not migrate emptyDir data, repair storage, or delete a PVC" in text
    assert "Existing PVC" in text
    assert "will not delete" in text
    assert "ReadWriteOnce" in text
    assert "state: absent" not in text
    assert "kind: PersistentVolumeClaim" in text
    assert "Files already on the" in text or "contents are preserved" in text


def test_existing_healthy_install_skips_remount() -> None:
    text = PERSIST.read_text(encoding="utf-8")
    assert "already mounts" in text
    assert "No storage remount is required" in text
    assert "grafana_install_persist_live_data_on_pvc" in text


def test_fresh_install_mounts_pvc_from_the_start() -> None:
    install = INSTALL.read_text(encoding="utf-8")
    persist = PERSIST.read_text(encoding="utf-8")
    assert "grafana_install_cr_mount_pvc_now" in install
    assert "Wait until Grafana Deployment mounts grafana-data from the PVC" in persist
    assert "Fresh installs mount this PVC" in persist


def test_existing_populated_pvc_is_reused_not_failed() -> None:
    persist = PERSIST.read_text(encoding="utf-8")
    assert "Existing PVC contents are preserved" in persist
    assert "unrelated" not in persist
    assert "will not overwrite" not in persist
    assert "GRAFANA_SQLITE_PRESENT" not in persist
    assert "kind: Pod" not in persist or "grafana-ado-migrate" not in persist


def test_existing_emptydir_is_preserved_without_migration() -> None:
    persist = PERSIST.read_text(encoding="utf-8")
    install = INSTALL.read_text(encoding="utf-8")
    assert "Preserve an existing emptyDir Grafana instance" in persist
    assert "grafana_install_persist_preserve_emptydir" in persist
    assert "does not migrate or remount it during normal" in persist
    assert "migrate-grafana-emptydir.yml" not in persist
    assert "grafana-ado-migrate" not in persist
    assert "not (grafana_install_cr_mount_pvc_now" in install
    assert "grafana_install_cr_mount_pvc_now" in persist
    assert not MIGRATE.exists()


def test_repeated_execution_reuses_existing_storage() -> None:
    persist = PERSIST.read_text(encoding="utf-8")
    assert "reuse existing compatible claim" in persist
    assert "already mounts" in persist
    assert "Existing PVC contents are preserved" in persist


def test_config_restart_does_not_discard_emptydir_data() -> None:
    patch = PATCH.read_text(encoding="utf-8")
    assert "grafana_install_config_restart_on_emptydir" in patch
    assert "left the running pods in place" in patch
    assert "when: not (grafana_install_config_restart_on_emptydir | default(false) | bool)" in patch
    assert "wait-grafana-api-ready.yml" in PERSIST.read_text(encoding="utf-8")
    assert WAIT.is_file()


def test_default_scc_is_restricted_v2() -> None:
    install = INSTALL.read_text(encoding="utf-8")
    defaults = DEFAULTS.read_text(encoding="utf-8")
    persist = PERSIST.read_text(encoding="utf-8")
    assert "system:openshift:scc:privileged" not in install
    assert "grafana_install_grant_elevated_scc | default(false) | bool" in install
    assert "grafana_install_grant_elevated_scc: false" in defaults
    assert "restricted-v2" in install
    assert "when: grafana_install_grant_elevated_scc | default(false) | bool" in install
    assert "system:openshift:scc:privileged" not in persist
    assert "grafana-ado-migrate" not in defaults


def test_oidc_and_email_mount_persistence_before_restart() -> None:
    oidc = OIDC_CFG.read_text(encoding="utf-8")
    email = EMAIL_CFG.read_text(encoding="utf-8")
    assert oidc.index("ensure-grafana-persistence.yml") < oidc.index(
        "build-grafana-oidc-config.yml"
    )
    assert "when: grafana_install_oidc_enabled | bool" in oidc
    assert email.index("ensure-grafana-persistence.yml") < email.index(
        "build-grafana-email-config.yml"
    )


def test_uninstall_keeps_grafana_data_pvc() -> None:
    text = DELETE.read_text(encoding="utf-8")
    assert "Keep Grafana data PVC when the Grafana CR is removed" in text
    assert "grafana-pvc" in text
    persist_delete = "kind: PersistentVolumeClaim" in text and "grafana-pvc" in text
    assert persist_delete
    assert text.index("Keep Grafana data PVC") < text.index(
        "Delete Grafana instance using Operator"
    )


def test_oidc_keeps_groups_scope_and_requires_explicit_attach() -> None:
    build = OIDC_BUILD.read_text(encoding="utf-8")
    groups = OIDC_GROUPS.read_text(encoding="utf-8")
    defaults = DEFAULTS.read_text(encoding="utf-8")
    assert "+ ['groups']" in build
    assert "ensure-grafana-oidc-groups-scope.yml" in build
    assert "does not drop" in groups or "Do not drop groups" in groups
    assert "default-client-scopes" in groups
    assert "attach_groups_scope" in groups
    assert "not authorized" in groups
    assert "method: PUT" in groups
    assert groups.index("not authorized") < groups.index("method: PUT")
    assert "grafana_install_oidc_attach_groups_scope: false" in defaults
    assert "role_attribute_path" in build
    assert "contains(groups[*]" in build
    assert "without admin credentials" in groups or "Manual OIDC" in groups
