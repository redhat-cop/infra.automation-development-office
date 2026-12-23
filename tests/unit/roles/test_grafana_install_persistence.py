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
DELETE = ROOT / "roles/grafana_install/tasks/delete-grafana-operator.yml"
DEFAULTS = ROOT / "roles/grafana_install/defaults/main.yml"
WAIT = ROOT / "roles/grafana_install/tasks/wait-grafana-api-ready.yml"


def test_generated_grafana_cr_mounts_pvc_and_omits_ingress_enabled() -> None:
    text = INSTALL.read_text(encoding="utf-8")
    assert "ingress:\n          enabled: true" not in text
    assert "claimName" in text
    assert "grafana-data" in text
    assert "grafana-pvc" in text
    assert "type: Recreate" in text
    assert "storageClassName: \"{{ grafana_install_effective_storage_class }}\"" in text
    assert "storage: \"{{ grafana_install_effective_storage_size }}\"" in text
    assert "persistentVolumeClaim:" in text
    assert "grafana_install_cr_mount_pvc_now" in text
    assert "Keep an existing emptyDir Grafana data volume" in text


def test_persistence_reuses_pvc_and_never_deletes_it() -> None:
    text = PERSIST.read_text(encoding="utf-8")
    migrate = MIGRATE.read_text(encoding="utf-8")
    assert "grafana-pvc" in text
    assert "/var/lib/grafana" in text
    assert "never deletes a PVC" in text
    assert "Existing PVC" in text
    assert "will not delete" in text
    assert "ReadWriteOnce" in text
    assert "state: absent" not in text
    assert "grafana-postgres" in text
    assert "kind: PersistentVolumeClaim" in text
    assert "state: absent" in migrate
    assert "kind: Pod" in migrate
    assert "grafana-ado-migrate" in migrate
    assert "will not delete the PVC" in migrate or "will not delete" in migrate


def test_existing_healthy_install_skips_remount() -> None:
    text = PERSIST.read_text(encoding="utf-8")
    assert "already mounts" in text
    assert "No storage remount is required" in text
    assert "grafana_install_persist_live_data_on_pvc" in text


def test_emptydir_without_data_remounts_directly() -> None:
    text = PERSIST.read_text(encoding="utf-8")
    assert "no" in text and "database or local files to preserve" in text
    assert "migrate-grafana-emptydir.yml" in text
    assert "grafana_install_emptydir_has_data" in text


def test_emptydir_with_sqlite_migrates_instead_of_failing() -> None:
    persist = PERSIST.read_text(encoding="utf-8")
    migrate = MIGRATE.read_text(encoding="utf-8")
    assert "GRAFANA_SQLITE_PRESENT" in persist
    assert "would hide that database" not in persist
    assert "will not discard it" not in persist
    assert "copy leftover" not in persist.lower() or "copied first" in persist
    assert "sqlite3" in migrate
    assert ".backup" in migrate
    assert "grafana.db-wal" in migrate
    assert "PRAGMA integrity_check" in migrate
    assert "SQLite format 3" in migrate
    assert ".ado-grafana-migration" in migrate
    assert "backup_ready" in migrate
    assert "resume" in migrate.lower() or "resume_ready" in migrate
    assert "unrelated" in migrate
    assert "restricted" in migrate.lower() or "runAsNonRoot" in migrate
    assert "fsGroup:" in migrate
    assert "grafana_install_migrate_fsgroup" in migrate
    assert "seccompProfile:" in migrate
    assert "RuntimeDefault" in migrate
    assert "Remove a leftover Grafana PVC migration helper before start" in migrate
    assert "system:openshift:scc:privileged" not in migrate
    assert "wait-grafana-api-ready.yml" in persist
    assert WAIT.is_file()


def test_restarting_grafana_is_waited_not_failed_immediately() -> None:
    text = PERSIST.read_text(encoding="utf-8")
    assert "Wait until Grafana finishes restarting" in text
    assert "until:" in text
    assert "no Grafana pod was" not in text


def test_default_scc_is_restricted_v2() -> None:
    install = INSTALL.read_text(encoding="utf-8")
    defaults = DEFAULTS.read_text(encoding="utf-8")
    migrate = MIGRATE.read_text(encoding="utf-8")
    assert "system:openshift:scc:privileged" not in install
    assert "grafana_install_grant_elevated_scc | default(false) | bool" in install
    assert "grafana_install_grant_elevated_scc: false" in defaults
    assert "restricted-v2" in install
    assert "when: grafana_install_grant_elevated_scc | default(false) | bool" in install
    assert "runAsNonRoot: true" in migrate
    assert "system:openshift:scc:privileged" not in migrate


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
