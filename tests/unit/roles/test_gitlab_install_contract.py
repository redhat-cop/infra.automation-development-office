"""gitlab_install source implements the customer-independent install contract."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INSTALL = ROOT / "roles/gitlab_install/tasks/install-gitlab-operator.yml"
CONTRACT = ROOT / "roles/gitlab_install/tasks/resolve-gitlab-install-contract.yml"
DEPS = ROOT / "roles/gitlab_install/tasks/install-gitlab-external-deps.yml"
OBJECT = ROOT / "roles/gitlab_install/tasks/configure-gitlab-object-storage.yml"
REDIS = ROOT / "roles/gitlab_install/tasks/provision-gitlab-redis.yml"
DEFAULTS = ROOT / "roles/gitlab_install/defaults/main.yml"
MAIN = ROOT / "roles/gitlab_install/tasks/main.yml"
POSTGRES = ROOT / "roles/gitlab_install/tasks/provision-gitlab-postgres.yml"
PLAYBOOK = ROOT / "roles/bootstrap_generate_playbook_repo/files/playbooks/gitlab/ado-deploy-and-configure-bootstrap.yml"


def test_chart_discovery_still_runs_before_dependencies():
    text = INSTALL.read_text(encoding="utf-8")
    assert text.index("resolve-gitlab-chart-version.yml") < text.index("install-gitlab-external-deps.yml")
    assert "gitlab_build_cr" in text
    assert "gitlab_validate_chart_values" in text
    assert "spec.chart['values']" in text
    assert "dryRun=All" in text


def test_gitlab_does_not_deploy_or_delete_object_storage():
    role = ROOT / "roles/gitlab_install"
    text = OBJECT.read_text(encoding="utf-8")
    assert "kind: Secret" in text
    for forbidden in ("Deployment", "PersistentVolumeClaim", "kind: Service", "state: absent", "lookup('password'"):
        assert forbidden not in text
    resolve = (role / "tasks/resolve-gitlab-object-storage.yml").read_text(encoding="utf-8")
    assert "kubernetes.core.k8s:" not in resolve
    assert "method: POST" not in resolve
    for path in (role / "tasks").glob("*.yml"):
        body = path.read_text(encoding="utf-8")
        assert "gitlab-object-storage-auth" not in body
        assert "gitlab-minio" not in body
        assert "ocp_minio" not in body
    defaults = DEFAULTS.read_text(encoding="utf-8")
    for retired in ("object_storage_mode", "object_storage_image", "object_storage_storage_", "gitlab_install_minio"):
        assert retired not in defaults
    assert "gitlab_install_object_storage_create_buckets: false" in defaults
    assert "'buckets': gitlab_install_object_storage_resolution.buckets" in INSTALL.read_text(encoding="utf-8")


def test_gitlab_has_no_provider_specific_integration():
    # Guard against coupling GitLab to one S3 provider. Only Helm values that
    # disable the chart-bundled service and legacy messages may name it.
    role = ROOT / "roles/gitlab_install"
    files = [DEFAULTS, *(role / "tasks").glob("*.yml"), ROOT / "plugins/filter/gitlab_install.py",
             ROOT / "roles/bootstrap_generate_env_vars/files/overlay_preflight_component_values.py",
             ROOT / "roles/bootstrap_resolve_component/files/components_defaults.yml"]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert "object_storage_use_minio" not in text and "object_storage_minio" not in text, path
    for path in (role / "tasks").glob("*.yml"):
        assert "minio" not in path.read_text(encoding="utf-8").lower(), path


def test_redis_uses_pvc_and_secret():
    text = REDIS.read_text(encoding="utf-8")
    assert "persistentVolumeClaim" in text
    assert "gitlab-redis-secret" in text
    assert "emptyDir" in text  # existing emptyDir Redis fails instead of being reused


def test_gitlab_install_never_force_deletes_pods():
    assert "recover" not in MAIN.read_text(encoding="utf-8")
    assert "recover_stuck_pods" not in DEFAULTS.read_text(encoding="utf-8")
    for path in MAIN.parent.glob("*.yml"):
        body = path.read_text(encoding="utf-8")
        assert "grace_period_seconds" not in body and "recover_stuck" not in body, path


def test_gitlab_install_never_resets_postgres():
    for path in [DEFAULTS, *MAIN.parent.glob("*.yml")]:
        body = path.read_text(encoding="utf-8")
        assert "postgres_reset_data" not in body and "postgresql-15" not in body, path
    assert "state: absent" not in POSTGRES.read_text(encoding="utf-8")


def test_postgres_does_not_reuse_root_password():
    text = POSTGRES.read_text(encoding="utf-8")
    assert "gitlab_install_admin_password" not in text
    playbook = PLAYBOOK.read_text(encoding="utf-8")
    assert "gitlab_install_root_password, true" not in playbook


def test_chart10_dependencies_include_redis_and_object_storage():
    text = DEPS.read_text(encoding="utf-8")
    assert "provision-gitlab-redis.yml" in text
    assert "configure-gitlab-object-storage.yml" in text


def test_contract_lists_storage_classes_with_the_openshift_api():
    text = CONTRACT.read_text(encoding="utf-8")
    assert "/apis/storage.k8s.io/v1/storageclasses" in text
    assert "resolve-gitlab-object-storage.yml" in text
    assert "gitlab_chart_major" in text


def test_aap_and_standalone_share_gitlab_install_playbook():
    playbook = PLAYBOOK.read_text(encoding="utf-8")
    jt = (
        ROOT
        / "roles/bootstrap_controller/files/job_templates/ado-gitlab-deploy-and-configure-bootstrap.jt.yml"
    ).read_text(encoding="utf-8")
    assert "infra.automation_development_office.gitlab_install" in playbook
    assert "playbooks/gitlab/ado-deploy-and-configure-bootstrap.yml" in jt
    assert "gitlab_install_object_storage_mode" not in playbook
    assert "gitlab_install_recover_stuck_pods" not in playbook
