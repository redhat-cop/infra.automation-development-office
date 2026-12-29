# Copyright: Contributors to the Automation Development Office project
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""GitLab install helpers for CR schema, chart values, storage, TLS, and diagnostics.

The installed GitLab Operator CRD is the source of allowed spec fields.
Helm compatibility is checked separately because spec.chart.values is free-form.
"""

from __future__ import annotations

from typing import Any


DOCUMENTATION = r"""
  name: gitlab_install
  short_description: Build and validate GitLab Operator install artifacts
  version_added: "2.1.4"
  description:
    - Build a GitLab custom resource that matches the installed CRD.
    - Validate chart-specific values, storage, TLS, and image pins.
    - Summarize pod readiness without dumping credentials.
  options: {}
"""

EXAMPLES = r"""
cr: "{{ gitlab_install_cr_inputs | infra.automation_development_office.gitlab_build_cr }}"
"""

RETURN = r"""
  _value:
    description: Filter result
    type: raw
"""

CHART10_BUCKETS = {
    "artifacts": "gitlab-artifacts",
    "lfs": "git-lfs",
    "uploads": "gitlab-uploads",
    "packages": "gitlab-packages",
    "registry": "gitlab-registry",
    "backups": "gitlab-backups",
    "tmp": "gitlab-tmp",
}

PUBLIC_IMAGE_MARKERS = (
    "docker.io/",
    "quay.io/",
    "ghcr.io/",
    "registry.gitlab.com/",
    "minio/minio",
    "redis:",
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def gitlab_chart_major(version: Any) -> int:
    text = _text(version)
    if not text:
        return 0
    try:
        return int(text.split(".", 1)[0])
    except ValueError:
        return 0


def gitlab_crd_spec_fields(crd: Any) -> list[str]:
    spec = (
        _as_dict(crd)
        .get("spec", {})
        .get("versions", [{}])
    )
    versions = spec if isinstance(spec, list) else []
    chosen = {}
    for item in versions:
        if _as_dict(item).get("name") == "v1beta1":
            chosen = item
            break
    if not chosen and versions:
        chosen = versions[0]
    properties = (
        _as_dict(chosen)
        .get("schema", {})
        .get("openAPIV3Schema", {})
        .get("properties", {})
        .get("spec", {})
        .get("properties", {})
    )
    return sorted(_as_dict(properties).keys())


def gitlab_registry_hostname(hostname: Any) -> str:
    host = _text(hostname)
    if not host:
        return ""
    if host.startswith("gitlab.") or host.startswith("gitlab-"):
        return "registry." + host.split(".", 1)[-1] if "." in host else "registry." + host
    if "." in host:
        return "registry." + host.split(".", 1)[-1]
    return "registry." + host


def gitlab_required_buckets(overrides: Any = None) -> dict[str, str]:
    buckets = dict(CHART10_BUCKETS)
    for key, value in _as_dict(overrides).items():
        text = _text(value)
        if key in buckets and text:
            buckets[key] = text
    return buckets


def gitlab_image_is_pinned(image: Any) -> bool:
    text = _text(image)
    if not text:
        return False
    if "@sha256:" in text:
        return True
    name = text.rsplit("/", 1)[-1]
    if ":" not in name:
        return False
    tag = name.rsplit(":", 1)[-1]
    if tag in {"", "stable", "main", "master"}:
        return False
    # registry.redhat.io :latest is the published stream tag used by other ADO roles.
    if tag == "latest":
        return text.startswith("registry.redhat.io/")
    return True


def gitlab_image_report(images: Any, disconnected: Any = False) -> dict[str, Any]:
    report = {"ok": True, "unpinned": [], "public": [], "limitations": []}
    disconnected_on = bool(disconnected)
    for name, image in _as_dict(images).items():
        text = _text(image)
        if not gitlab_image_is_pinned(text):
            report["unpinned"].append({"name": name, "image": text})
        lowered = text.lower()
        if any(marker in lowered for marker in PUBLIC_IMAGE_MARKERS) and not lowered.startswith(
            "registry.redhat.io/"
        ):
            report["public"].append({"name": name, "image": text})
    if report["unpinned"]:
        report["ok"] = False
    if disconnected_on and report["public"]:
        report["ok"] = False
        report["limitations"].append(
            "Disconnected installs must override public GitLab dependency images "
            "with mirrored references. ADO does not mirror operator, chart, or workload images."
        )
    elif report["public"]:
        report["limitations"].append(
            "Some GitLab dependency images are published outside registry.redhat.io. "
            "Disconnected clusters need customer-provided mirrors for those images, "
            "the GitLab Operator catalog, and the chart operand images."
        )
    return report


def gitlab_storage_suitable(storage_class: Any, component: str = "gitaly") -> dict[str, Any]:
    item = _as_dict(storage_class)
    name = _text(item.get("metadata", {}).get("name") or item.get("name"))
    if not name:
        return {
            "ok": False,
            "reason": f"A StorageClass is required for GitLab {component} persistent data.",
        }
    provisioner = _text(item.get("provisioner"))
    if provisioner.endswith("nfs") or "nfs" in provisioner.lower():
        if component == "gitaly":
            return {
                "ok": False,
                "reason": (
                    f"StorageClass {name} uses NFS provisioner {provisioner}. "
                    "Gitaly requires a filesystem that supports POSIX file locking. "
                    "Choose a block or other Gitaly-suitable StorageClass."
                ),
            }
    return {"ok": True, "reason": f"StorageClass {name} is usable for GitLab {component}."}


def gitlab_default_storage_class(items: Any) -> str:
    classes = items if isinstance(items, list) else []
    defaults = []
    for item in classes:
        meta = _as_dict(_as_dict(item).get("metadata"))
        annotations = _as_dict(meta.get("annotations"))
        flag = _text(
            annotations.get("storageclass.kubernetes.io/is-default-class")
            or annotations.get("storageclass.beta.kubernetes.io/is-default-class")
        ).lower()
        if flag == "true":
            defaults.append(_text(meta.get("name")))
    if len(defaults) == 1:
        return defaults[0]
    return ""


def gitlab_tls_route_plan(mode: Any, hostname: Any, secret_name: Any = "") -> dict[str, Any]:
    tls_mode = _text(mode).lower() or "edge"
    host = _text(hostname)
    secret = _text(secret_name) or "gitlab-tls-secret"
    if tls_mode == "edge":
        return {
            "mode": "edge",
            "termination": "edge",
            "secret_name": "",
            "chart_annotations": {"route.openshift.io/termination": "edge"},
            "ingress_tls_secret": "",
            "reason": (
                f"OpenShift ingress certificate terminates TLS for {host}. "
                "The Route must use edge termination."
            ),
        }
    return {
        "mode": tls_mode,
        "termination": "edge",
        "secret_name": secret,
        "chart_annotations": {"route.openshift.io/termination": "edge"},
        "ingress_tls_secret": secret,
        "reason": (
            f"TLS mode {tls_mode} supplies Secret {secret}. "
            "ADO copies that certificate onto the OpenShift Route. A Secret alone "
            "does not configure the Route."
        ),
    }


def gitlab_validate_chart_values(values: Any, chart_version: Any) -> dict[str, Any]:
    chart_values = _as_dict(values)
    errors: list[str] = []
    major = gitlab_chart_major(chart_version)
    global_values = _as_dict(chart_values.get("global"))
    hosts = _as_dict(global_values.get("hosts"))
    gitlab_host = _as_dict(hosts.get("gitlab")).get("name")
    if not _text(gitlab_host):
        errors.append("chart values must set global.hosts.gitlab.name")
    nginx = _as_dict(chart_values.get("nginx-ingress"))
    if nginx.get("enabled") is not False:
        errors.append("OpenShift installs must set nginx-ingress.enabled=false")
    ingress = _as_dict(global_values.get("ingress"))
    if _text(ingress.get("class")) != "none":
        errors.append("OpenShift Routes require global.ingress.class=none")
    gitaly = _as_dict(_as_dict(chart_values.get("gitlab")).get("gitaly"))
    persistence = _as_dict(gitaly.get("persistence"))
    if persistence.get("enabled") is False:
        errors.append("Gitaly persistence.enabled=false would store repositories on emptyDir")
    if major >= 10:
        if _as_dict(chart_values.get("postgresql")).get("install") is not False:
            errors.append("chart 10 requires postgresql.install=false")
        if _as_dict(chart_values.get("redis")).get("install") is not False:
            errors.append("chart 10 requires redis.install=false")
        if _as_dict(chart_values.get("minio")).get("enabled") is not False:
            errors.append("chart 10 requires minio.enabled=false")
        psql = _as_dict(global_values.get("psql"))
        redis = _as_dict(global_values.get("redis"))
        object_store = _as_dict(_as_dict(global_values.get("appConfig")).get("object_store"))
        if not _text(psql.get("host")):
            errors.append("chart 10 requires global.psql.host")
        if not _text(_as_dict(psql.get("password")).get("secret")):
            errors.append("chart 10 requires global.psql.password.secret")
        if not _text(redis.get("host")):
            errors.append("chart 10 requires global.redis.host")
        if object_store.get("enabled") is not True:
            errors.append("chart 10 requires global.appConfig.object_store.enabled=true")
        connection = _as_dict(object_store.get("connection"))
        if not _text(connection.get("secret")) or not _text(connection.get("key")):
            errors.append("chart 10 requires an object storage connection secret")
        app_config = _as_dict(global_values.get("appConfig"))
        for key in ("artifacts", "lfs", "uploads", "packages"):
            if not _text(_as_dict(app_config.get(key)).get("bucket")):
                errors.append(f"chart 10 requires global.appConfig.{key}.bucket")
        if not _text(_as_dict(global_values.get("registry")).get("bucket")):
            errors.append("chart 10 requires global.registry.bucket")
        registry = _as_dict(chart_values.get("registry"))
        storage = _as_dict(registry.get("storage"))
        if not _text(storage.get("secret")):
            errors.append("chart 10 requires registry.storage.secret")
    return {"ok": not errors, "errors": errors}


def gitlab_build_cr(params: Any) -> dict[str, Any]:
    data = _as_dict(params)
    hostname = _text(data.get("hostname"))
    chart_version = _text(data.get("chart_version"))
    allowed = data.get("crd_spec_fields") or ["chart"]
    if not isinstance(allowed, list) or not allowed:
        allowed = ["chart"]
    buckets = gitlab_required_buckets(data.get("buckets"))
    tls_plan = gitlab_tls_route_plan(
        data.get("tls_mode"),
        hostname,
        data.get("tls_secret_name"),
    )
    storage_class = _text(data.get("storage_class"))
    storage_size = _text(data.get("storage_size")) or "50Gi"
    values: dict[str, Any] = {
        "nginx-ingress": {"enabled": False},
        "installCertmanager": False,
        "certmanager": {"install": False},
        "global": {
            "hosts": {
                "gitlab": {"name": hostname},
                "registry": {"name": gitlab_registry_hostname(hostname)},
            },
            "ingress": {
                "class": "none",
                "annotations": tls_plan["chart_annotations"],
                "configureCertmanager": False,
            },
        },
        "gitlab": {
            "gitaly": {
                "persistence": {
                    "enabled": True,
                    "size": storage_size,
                }
            }
        },
    }
    if storage_class:
        values["global"]["storageClass"] = storage_class
        values["gitlab"]["gitaly"]["persistence"]["storageClass"] = storage_class
    if tls_plan["ingress_tls_secret"]:
        values["global"]["ingress"]["tls"] = {"secretName": tls_plan["ingress_tls_secret"]}
    replicas = data.get("replicas")
    try:
        replica_count = int(replicas)
    except (TypeError, ValueError):
        replica_count = 0
    if replica_count > 0:
        values["gitlab"]["webservice"] = {
            "minReplicas": replica_count,
            "maxReplicas": replica_count,
        }
    if gitlab_chart_major(chart_version) < 10 and _text(data.get("postgres_host")):
        values["postgresql"] = {"install": False}
        values["global"]["psql"] = {
            "host": _text(data.get("postgres_host")),
            "port": int(data.get("postgres_port") or 5432),
            "database": "gitlabhq_production",
            "username": _text(data.get("postgres_user")) or "gitlab",
            "password": {"secret": "gitlab-db-secret", "key": "POSTGRES_PASSWORD"},
        }
    if gitlab_chart_major(chart_version) >= 10:
        values["postgresql"] = {"install": False}
        values["redis"] = {"install": False}
        values["minio"] = {"enabled": False}
        values["global"]["psql"] = {
            "host": _text(data.get("postgres_host")) or "gitlab-postgresql",
            "port": int(data.get("postgres_port") or 5432),
            "database": "gitlabhq_production",
            "username": _text(data.get("postgres_user")) or "gitlab",
            "password": {"secret": "gitlab-db-secret", "key": "POSTGRES_PASSWORD"},
        }
        redis_values = {
            "host": _text(data.get("redis_host")) or "gitlab-redis",
            "port": int(data.get("redis_port") or 6379),
        }
        if _text(data.get("redis_secret")):
            redis_values["auth"] = {
                "secret": _text(data.get("redis_secret")),
                "key": "password",
            }
        values["global"]["redis"] = redis_values
        values["global"]["appConfig"] = {
            "object_store": {
                "enabled": True,
                "connection": {"secret": "gitlab-object-storage", "key": "connection"},
            },
            "artifacts": {"bucket": buckets["artifacts"]},
            "lfs": {"bucket": buckets["lfs"]},
            "uploads": {"bucket": buckets["uploads"]},
            "packages": {"bucket": buckets["packages"]},
            "backups": {"bucket": buckets["backups"], "tmpBucket": buckets["tmp"]},
        }
        values["global"]["registry"] = {"bucket": buckets["registry"]}
        values["registry"] = {
            "storage": {"secret": "gitlab-registry-storage", "key": "config"}
        }
        values["gitlab"]["toolbox"] = {
            "backups": {
                "objectStorage": {
                    "config": {"secret": "gitlab-backup-storage", "key": "config"}
                }
            }
        }
    spec: dict[str, Any] = {"chart": {"version": chart_version, "values": values}}
    if "certmanager" in allowed:
        spec["certmanager"] = {"install": False}
    if "gitlab" in allowed:
        spec["gitlab"] = {
            "rootPassword": {
                "valueFrom": {
                    "secretKeyRef": {
                        "name": "gitlab-root-password-secret",
                        "key": "password",
                    }
                }
            }
        }
    if "router" in allowed:
        spec["router"] = {"hostname": hostname}
        if tls_plan["ingress_tls_secret"]:
            spec["router"]["tls"] = {"secretName": tls_plan["ingress_tls_secret"]}
    return {
        "apiVersion": "apps.gitlab.com/v1beta1",
        "kind": "GitLab",
        "metadata": {"name": "gitlab", "namespace": _text(data.get("namespace")) or "gitlab-system"},
        "spec": spec,
    }


def gitlab_sanitize_pod_status(pods: Any) -> list[dict[str, str]]:
    summary = []
    for pod in pods if isinstance(pods, list) else []:
        item = _as_dict(pod)
        meta = _as_dict(item.get("metadata"))
        status = _as_dict(item.get("status"))
        waiting = ""
        message = ""
        for container in status.get("containerStatuses") or []:
            state = _as_dict(_as_dict(container).get("state"))
            wait = _as_dict(state.get("waiting"))
            if wait:
                waiting = _text(wait.get("reason"))
                message = _text(wait.get("message"))
                break
        summary.append({
            "name": _text(meta.get("name")),
            "phase": _text(status.get("phase")) or "Unknown",
            "reason": waiting or _text(status.get("reason")),
            "message": message,
        })
    return summary


def gitlab_existing_cr_facts(existing: Any) -> dict[str, str]:
    resource = _as_dict(existing)
    spec = _as_dict(resource.get("spec"))
    chart = _as_dict(spec.get("chart"))
    values = _as_dict(chart.get("values"))
    global_values = _as_dict(values.get("global"))
    hosts = _as_dict(_as_dict(global_values.get("hosts")).get("gitlab"))
    psql = _as_dict(global_values.get("psql"))
    redis = _as_dict(global_values.get("redis"))
    object_store = _as_dict(_as_dict(global_values.get("appConfig")).get("object_store"))
    return {
        "chart_version": _text(chart.get("version")),
        "hostname": _text(hosts.get("name") or _as_dict(spec.get("router")).get("hostname")),
        "postgres_host": _text(psql.get("host")),
        "redis_host": _text(redis.get("host")),
        "storage_class": _text(
            global_values.get("storageClass")
            or _as_dict(_as_dict(_as_dict(values.get("gitlab")).get("gitaly")).get("persistence")).get("storageClass")
        ),
        "object_store_enabled": "true" if object_store.get("enabled") is True else "",
    }


def gitlab_infer_object_storage_mode(
    requested: Any,
    existing_cr: Any = False,
    dedicated_deploy_exists: Any = False,
) -> dict[str, Any]:
    mode = _text(requested).lower()
    if mode in {"dedicated", "external"}:
        return {"ok": True, "mode": mode, "reason": f"Object storage mode is {mode}."}
    if bool(dedicated_deploy_exists):
        return {
            "ok": True,
            "mode": "dedicated",
            "reason": "Existing dedicated GitLab object storage is preserved.",
        }
    if bool(existing_cr):
        return {
            "ok": True,
            "mode": "external",
            "reason": (
                "Existing GitLab is present and no dedicated gitlab-object-storage "
                "Deployment was found. Existing S3-compatible storage is preserved."
            ),
        }
    return {
        "ok": False,
        "mode": "",
        "reason": (
            "New chart 10 installs need gitlab_install_object_storage_mode set to "
            "dedicated or external."
        ),
    }


def gitlab_existing_migration_conflict(existing: Any, requested: Any) -> str:
    current = _as_dict(existing)
    wanted = _as_dict(requested)
    checks = (
        ("chart_version", "chart version"),
        ("object_storage_endpoint", "object storage endpoint"),
        ("postgres_host", "PostgreSQL host"),
        ("redis_host", "Redis host"),
        ("storage_class", "storage class"),
    )
    for key, label in checks:
        old = _text(current.get(key))
        new = _text(wanted.get(key))
        if old and new and old != new:
            return (
                f"Existing GitLab {label} is {old}. The requested value {new} "
                "requires a migration. ADO does not migrate GitLab data automatically."
            )
    return ""


class FilterModule:
    def filters(self):
        return {
            "gitlab_chart_major": gitlab_chart_major,
            "gitlab_crd_spec_fields": gitlab_crd_spec_fields,
            "gitlab_registry_hostname": gitlab_registry_hostname,
            "gitlab_required_buckets": gitlab_required_buckets,
            "gitlab_image_is_pinned": gitlab_image_is_pinned,
            "gitlab_image_report": gitlab_image_report,
            "gitlab_storage_suitable": gitlab_storage_suitable,
            "gitlab_default_storage_class": gitlab_default_storage_class,
            "gitlab_tls_route_plan": gitlab_tls_route_plan,
            "gitlab_validate_chart_values": gitlab_validate_chart_values,
            "gitlab_build_cr": gitlab_build_cr,
            "gitlab_sanitize_pod_status": gitlab_sanitize_pod_status,
            "gitlab_existing_cr_facts": gitlab_existing_cr_facts,
            "gitlab_infer_object_storage_mode": gitlab_infer_object_storage_mode,
            "gitlab_existing_migration_conflict": gitlab_existing_migration_conflict,
        }
