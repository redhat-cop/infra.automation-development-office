# Copyright: Contributors to the Automation Development Office project
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""GitLab install helpers for CR schema, chart values, storage, TLS, and diagnostics.

The installed GitLab Operator CRD is the source of allowed spec fields.
Helm compatibility is checked separately because spec.chart.values is free-form.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import re
import ssl
import urllib.parse
from typing import Any

import yaml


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
    "redis:",
)


def _text(value: Any) -> str:
    # "".join drops ansible-core 2.16 str subclasses that yaml.safe_dump rejects.
    return "".join(str(value or "").strip())


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _plain(value: Any) -> Any:
    """Copy a value without ansible-core 2.16 str subclasses."""
    if isinstance(value, dict):
        return {_text(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return "".join(value) if isinstance(value, str) else value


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


def gitlab_kas_hostname(hostname: Any) -> str:
    """GitLab Agent Server host beside the registry host in the same domain."""
    registry = gitlab_registry_hostname(hostname)
    return "kas." + registry.split(".", 1)[1] if registry else ""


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


def gitlab_storage_suitable(storage_class: Any, component: str = "gitaly",
                            allow_unsupported_nfs: Any = False) -> dict[str, Any]:
    item = _as_dict(storage_class)
    name = _text(item.get("metadata", {}).get("name") or item.get("name"))
    if not name:
        return {
            "ok": False,
            "reason": f"A StorageClass is required for GitLab {component} persistent data.",
        }
    provisioner = _text(item.get("provisioner"))
    if "nfs" in provisioner.lower():
        if component == "gitaly" and _flag(allow_unsupported_nfs):
            return {
                "ok": True,
                "unsupported_nfs": True,
                "reason": (
                    f"Using NFS StorageClass {name} ({provisioner}) for Gitaly because "
                    "gitlab_install_allow_unsupported_nfs is enabled. GitLab does not support "
                    "Gitaly on NFS. Performance, locking, and data integrity issues may occur."
                ),
            }
        if component == "gitaly":
            return {
                "ok": False,
                "reason": (
                    f"StorageClass {name} uses NFS provisioner {provisioner}. "
                    "GitLab does not support Gitaly on NFS. "
                    "Gitaly requires a filesystem that supports POSIX file locking. "
                    "Choose a block or other Gitaly-suitable StorageClass. "
                    "PostgreSQL and Redis can use a different StorageClass."
                ),
            }
    return {"ok": True, "reason": f"StorageClass {name} is usable for GitLab {component}."}


def gitlab_gitaly_storage_plan(params: Any) -> dict[str, Any]:
    """Resolve the Gitaly StorageClass. An existing Gitaly PVC is never moved."""
    data = _as_dict(params)
    requested = _text(data.get("requested"))
    existing = _as_dict(data.get("existing_cr"))
    recorded = gitlab_existing_cr_facts(existing)["storage_class"]
    pvc = _as_dict(data.get("pvc"))
    pvc_name = _text(_as_dict(pvc.get("metadata")).get("name"))
    current = _text(_as_dict(pvc.get("spec")).get("storageClassName"))
    chosen = requested or recorded or current or gitlab_default_storage_class(data.get("classes"))
    result = {"ok": True, "reason": "", "storage_class": chosen, "keep_template": False}
    if current and chosen != current:
        return {**result, "ok": False, "reason": (
            f"Existing Gitaly volume {pvc_name} uses StorageClass {current}. "
            f"The requested value {chosen} requires a migration. ADO does not migrate "
            f"GitLab data automatically. Set gitlab_install_storage_class to {current} or clear it."
        )}
    # StatefulSet volume templates cannot change, so an installed GitLab whose
    # CR left the class unset keeps it unset.
    result["keep_template"] = bool(existing and current and not recorded)
    return result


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
        gateway = _as_dict(global_values.get("gatewayApi"))
        if gateway.get("enabled") is not False or gateway.get("installEnvoy") is not False:
            errors.append("OpenShift Routes require global.gatewayApi.enabled=false and installEnvoy=false")
        if ingress.get("enabled") is not True:
            errors.append("OpenShift Routes require global.ingress.enabled=true on chart 10")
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
                # Without this the chart falls back to kas.example.com.
                "kas": {"name": gitlab_kas_hostname(hostname)},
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
    if gitlab_chart_major(chart_version) >= 10:
        # Chart 10 defaults to Gateway API with Envoy and turns Ingress off.
        # OpenShift builds Routes from Ingress objects. Chart 9 already defaults this way.
        values["global"]["gatewayApi"] = {"enabled": False, "installEnvoy": False, "configureCertmanager": False}
        values["global"]["ingress"]["enabled"] = True
        # The chart's KAS gRPC Ingress targets NGINX. Edge Routes carry WebSocket (wss://).
        values["global"]["kas"] = {"ingress": {"grpc": {"enabled": False}}}
    if storage_class and not _flag(data.get("keep_gitaly_template")):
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
    # New chart 9.x installs use the same external dependencies as chart 10.
    chart9_external = gitlab_chart_major(chart_version) == 9 and _flag(data.get("chart9_external"))
    if chart9_external:
        values["global"]["minio"] = {"enabled": False}
        values["prometheus"] = {"install": False}
    elif gitlab_chart_major(chart_version) < 10 and _text(data.get("postgres_host")):
        values["postgresql"] = {"install": False}
        values["global"]["psql"] = {
            "host": _text(data.get("postgres_host")),
            "port": int(data.get("postgres_port") or 5432),
            "database": "gitlabhq_production",
            "username": _text(data.get("postgres_user")) or "gitlab",
            "password": {"secret": "gitlab-db-secret", "key": "POSTGRES_PASSWORD"},
        }
    if gitlab_chart_major(chart_version) >= 10 or chart9_external:
        values["postgresql"] = {"install": False}
        values["redis"] = {"install": False}
        if not chart9_external:
            values["minio"] = {"enabled": False}
        values["global"]["psql"] = {
            "host": _text(data.get("postgres_host")) or "gitlab-postgresql",
            "port": int(data.get("postgres_port") or 5432),
            "database": "gitlabhq_production",
            "username": _text(data.get("postgres_user")) or "gitlab",
            "password": {"secret": "gitlab-db-secret", "key": "POSTGRES_PASSWORD"},
        }
        existing = _as_dict(data.get("existing_cr"))
        kept = _as_dict(_as_dict(_as_dict(_as_dict(existing.get("spec")).get("chart")).get("values")).get("global"))
        if existing:
            # An installed GitLab keeps its root password reference and database
            # settings. Without a reference, the chart's generated Secret stays in use.
            if _as_dict(kept.get("initialRootPassword")):
                values["global"]["initialRootPassword"] = _plain(kept["initialRootPassword"])
            values["global"]["psql"].update(_plain(_as_dict(kept.get("psql"))))
        else:
            values["global"]["initialRootPassword"] = {
                "secret": "gitlab-root-password-secret",
                "key": "password",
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
        refs = _as_dict(data.get("object_storage_refs"))

        def ref(name, secret, key):
            kept = _as_dict(refs.get(name))
            return {
                "secret": _text(kept.get("secret")) or secret,
                "key": _text(kept.get("key")) or key,
            }

        values["global"]["appConfig"] = {
            "object_store": {
                "enabled": True,
                "connection": ref("connection", "gitlab-object-storage", "connection"),
            },
            "artifacts": {"bucket": buckets["artifacts"]},
            "lfs": {"bucket": buckets["lfs"]},
            "uploads": {"bucket": buckets["uploads"]},
            "packages": {"bucket": buckets["packages"]},
            "backups": {"bucket": buckets["backups"], "tmpBucket": buckets["tmp"]},
        }
        # Trusted CAs for GitLab's outbound connections. Other installed entries are kept.
        custom_cas = [ca for ca in _plain(_as_dict(kept.get("certificates")).get("customCAs") or [])
                      if not _is_s3_ca(ca) or not (_flag(data.get("s3_ca")) or _flag(data.get("s3_replaced")))]
        if _flag(data.get("s3_ca")):
            custom_cas.append({"configMap": _text(data.get("s3_ca_configmap")) or S3_CA_CONFIGMAP,
                               "keys": [S3_CA_KEY]})
        if custom_cas:
            values["global"]["certificates"] = {"customCAs": custom_cas}
        values["global"]["registry"] = {"bucket": buckets["registry"]}
        values["registry"] = {
            "storage": ref("registry", "gitlab-registry-storage", "config")
        }
        values["gitlab"]["toolbox"] = {
            "backups": {
                "objectStorage": {
                    "config": ref("backup", "gitlab-backup-storage", "config")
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


def gitlab_chart9_dependencies(params: Any) -> dict[str, Any]:
    """Choose dependencies for a chart older than 10 before anything is created.

    mode "external": PostgreSQL, Redis, and S3 outside the chart, as for chart 10.
    mode "legacy": keep the values of a GitLab installed by an earlier release.
    """
    data = _as_dict(params)
    version = _text(data.get("chart_version"))
    existing = _as_dict(data.get("existing_cr"))
    def out(mode, reason):
        return {"ok": bool(mode), "mode": mode, "reason": reason}

    if existing:
        if gitlab_existing_cr_facts(existing)["object_store_enabled"] != "true":
            if _text(data.get("endpoint")):
                return out("", (
                    f"Existing GitLab chart {version} uses the chart-bundled MinIO. Moving "
                    "it to external S3 requires a migration. ADO does not migrate GitLab "
                    "data automatically. Clear the GitLab S3 settings to keep it."
                ))
            return out("legacy", f"Keeping the dependencies of installed GitLab chart {version}.")
    elif gitlab_chart_major(version) < 9:
        return out("", (
            f"GitLab chart {version} is older than the charts ADO installs. "
            "ADO installs chart 9.x and newer. Choose a newer chart or operator version."
        ))
    elif _flag(data.get("bundled_postgresql")):
        return out("", (
            f"New GitLab chart {version} installs do not use the chart-bundled PostgreSQL. "
            "Set gitlab_install_enable_postgresql to false."
        ))

    return out("external", (
        f"GitLab chart {version} uses PostgreSQL, Redis, and S3 storage outside the chart. "
        "The chart-bundled PostgreSQL, Redis, MinIO, and Prometheus are disabled."
    ))


# Source: https://docs.gitlab.com/install/requirements/#postgresql
# Chart major -> (GitLab major, minimum PostgreSQL, maximum PostgreSQL major, default image).
# Red Hat publishes no PostgreSQL 17 image. GitLab supports external PostgreSQL 18
# from 19.0 (https://docs.gitlab.com/update/deprecations/#support-for-postgresql-17).
POSTGRES_SUPPORT = {
    9: (18, (16, 5), 17, "registry.redhat.io/rhel9/postgresql-16:9.9-1798090327"),
    10: (19, (17, 0), 18, "registry.redhat.io/rhel9/postgresql-18:9.9-1798088098"),
}
# Earlier default, recognized only so that old configurations get the automatic
# choice. It is never used to create a database.
LEGACY_POSTGRES_IMAGE = "registry.redhat.io/rhel9/postgresql-15:latest"


def _postgres_range(support):
    _, (major, minor), maximum, _ = support
    low = f"{major}.{minor}" if minor else f"{major}.x"
    return f"PostgreSQL {low} through {maximum}.x"


def gitlab_postgres_image_version(image: Any) -> int:
    """Return the PostgreSQL major version named by an image, or 0."""
    text = _text(image).lower().split("@", 1)[0]
    name, _, tag = text.rsplit("/", 1)[-1].partition(":")
    match = re.search(r"postgres(?:ql)?[-_]?v?(1[0-9])(?:\D|$)", name)
    if not match and "postgres" in name:
        match = re.match(r"v?(1[0-9])(?:\D|$)", tag)
    return int(match.group(1)) if match else 0


def _existing_postgres_problem(version, chart, support, where=""):
    return (
        f"Existing PostgreSQL{where} is version {version}, but GitLab {support[0]}.x "
        f"(chart {chart}) supports {_postgres_range(support)}. Upgrade or replace the "
        "database outside ADO, then rerun. ADO does not upgrade or migrate databases "
        "and left the database, its credentials, and its volumes unchanged."
    )


def _workload_image(workload):
    pod = _as_dict(_as_dict(_as_dict(workload.get("spec")).get("template")).get("spec"))
    containers = [_as_dict(c) for c in pod.get("containers") or []]
    return next((_text(c.get("image")) for c in containers if c.get("name") == "postgres"),
                _text(containers[0].get("image")) if containers else "")


def gitlab_postgres_version_check(server_version: Any, chart_version: Any, existing: Any = False) -> dict[str, Any]:
    """Check a server_version_num value, such as 170004, against the chart."""
    chart = _text(chart_version)
    support = POSTGRES_SUPPORT.get(gitlab_chart_major(chart))
    text = _text(server_version)
    if not text.isdigit():
        return {"ok": False, "reason": "Could not read the external PostgreSQL server version."}
    number = int(text)
    major, minor = number // 10000, number % 10000
    if not support:
        return {"ok": True, "reason": (
            f"External PostgreSQL is {major}.{minor}. ADO has no verified PostgreSQL "
            f"range for chart {chart}, so confirm compatibility in the GitLab requirements."
        )}
    gitlab, minimum, maximum, _ = support
    if (major, minor) < minimum or major > maximum:
        if _flag(existing):
            return {"ok": False, "reason": _existing_postgres_problem(f"{major}.{minor}", chart, support)}
        return {"ok": False, "reason": (
            f"External PostgreSQL is {major}.{minor}, but GitLab {gitlab}.x (chart {chart}) "
            f"supports {_postgres_range(support)}. Provide a compatible server. "
            "ADO does not upgrade or migrate databases."
        )}
    return {"ok": True, "reason": f"External PostgreSQL {major}.{minor} is supported by GitLab {gitlab}.x."}


def gitlab_postgres_plan(params: Any) -> dict[str, Any]:
    """Choose the GitLab PostgreSQL image or external endpoint before creating anything.

    mode "create": new managed database. mode "keep": leave the existing database alone.
    mode "external": validate and connect an external server.
    """
    data = _as_dict(params)
    chart = _text(data.get("chart_version"))
    support = POSTGRES_SUPPORT.get(gitlab_chart_major(chart))
    existing = _as_dict(data.get("existing_cr"))
    name = _text(data.get("name")) or "gitlab-postgresql"
    managed = _flag(data.get("provision"), True)
    requested = _text(data.get("image"))
    if requested == LEGACY_POSTGRES_IMAGE:
        requested = ""
    default_image = support[3] if support else ""
    host = _text(data.get("host"))
    port = int(_text(data.get("port")) or 5432)
    match = re.fullmatch(r"([^:]+):([0-9]+)", host)
    if match:
        host, port = match.group(1), int(match.group(2))
    current = gitlab_existing_cr_facts(existing)["postgres_host"]
    keep_note = "ADO does not upgrade or migrate databases."

    chart_values = _as_dict(_as_dict(_as_dict(existing.get("spec")).get("chart")).get("values"))
    psql = _as_dict(_as_dict(chart_values.get("global")).get("psql"))
    legacy = _flag(data.get("legacy"))

    def out(mode, reason, image="", check=None):
        return {"ok": bool(mode), "mode": mode, "reason": reason, "image": image,
                "host": host, "port": port, "check": check or {}}

    def incompatible(image):
        version = gitlab_postgres_image_version(image)
        return bool(support and version and not support[1][0] <= version <= support[2])

    def live_check(target, client):
        # Read the server version with the connection the installed GitLab uses.
        password = _as_dict(psql.get("password"))
        return {
            "existing": True,
            "host": target,
            "port": int(_text(psql.get("port")) or 5432),
            "user": _text(psql.get("username")) or "gitlab",
            "database": _text(psql.get("database")) or "gitlabhq_production",
            "secret": _text(password.get("secret")) or "gitlab-db-secret",
            "key": _text(password.get("key")) or "POSTGRES_PASSWORD",
            "image": client,
        }

    def keep(reason, running, image):
        if incompatible(running):
            return out("", _existing_postgres_problem(
                gitlab_postgres_image_version(running), chart, support, f" {name} ({running})"))
        if support and current and not gitlab_postgres_image_version(running):
            return out("keep", reason, image, live_check(current, running or default_image))
        return out("keep", reason, image)

    if legacy:
        # Installs from earlier releases keep their previous behavior.
        pass
    elif current and managed and current != name:
        return out("", f"Existing GitLab uses PostgreSQL at {current}. Set "
                       f"gitlab_install_postgres_host to that server. {keep_note}")
    elif current and not managed and current != host:
        return out("", f"Existing GitLab uses PostgreSQL at {current}. The requested value "
                       f"{host or '(empty)'} requires a migration. {keep_note}")

    if not managed and not legacy:
        image = requested or default_image or POSTGRES_SUPPORT[10][3]
        if existing:
            target = current or host
            check = live_check(target, image) if support and target else None
            return out("keep", f"Keeping the existing PostgreSQL connection to {target}.", image, check)
        if not host or not _flag(data.get("has_password")):
            return out("", "External PostgreSQL needs gitlab_install_postgres_host and "
                           "gitlab_install_postgres_password.")
        return out("external", f"Checking external PostgreSQL at {host}:{port}.", image, {
            "existing": False, "host": host, "port": port,
            "user": _text(data.get("user")) or "gitlab", "database": "gitlabhq_production",
            "secret": "gitlab-postgres-check", "key": "PGPASSWORD", "image": image,
        })

    deployment = _as_dict(data.get("deployment"))
    running = _workload_image(deployment)
    statefulset = _as_dict(data.get("statefulset"))
    fallback = requested or default_image or POSTGRES_SUPPORT[10][3]

    if statefulset:
        return keep(f"Keeping the existing PostgreSQL StatefulSet {name}.",
                    _workload_image(statefulset), fallback)
    if deployment:
        if requested and requested != running:
            return out("", f"PostgreSQL {name} already runs {running}, but {requested} was "
                           f"requested. Clear gitlab_install_postgres_image to keep it. {keep_note}")
        return keep(f"Keeping the existing PostgreSQL {name} ({running}).", running,
                    running or fallback)
    if _flag(data.get("pvc")) and not requested:
        return out("", f"PVC {name} exists without a PostgreSQL Deployment, so ADO cannot tell "
                       "which version wrote its data. Set gitlab_install_postgres_image to an "
                       f"image of that same version. {keep_note}")
    image = requested or default_image
    if not image:
        return out("", f"ADO has no verified PostgreSQL default for chart {chart}. Set "
                       "gitlab_install_postgres_image to a version that chart supports.")
    if incompatible(image):
        return out("", f"PostgreSQL image {image} is not compatible with GitLab {support[0]}.x "
                       f"(chart {chart}), which supports {_postgres_range(support)}. Clear "
                       "gitlab_install_postgres_image to use the ADO default.")
    if not gitlab_postgres_image_version(image):
        return out("create", f"Using {image}. ADO could not read its PostgreSQL version; "
                             f"confirm it is {_postgres_range(support) if support else 'supported'}.", image)
    return out("create", f"Creating PostgreSQL {gitlab_postgres_image_version(image)} for chart {chart}.", image)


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
        if not waiting:
            for condition in status.get("conditions") or []:
                condition = _as_dict(condition)
                if condition.get("type") == "PodScheduled" and condition.get("status") == "False":
                    waiting = _text(condition.get("reason"))
                    message = _text(condition.get("message"))
        summary.append({
            "name": _text(meta.get("name")),
            "phase": "Terminating" if meta.get("deletionTimestamp") else _text(status.get("phase")) or "Unknown",
            "reason": waiting or _text(status.get("reason")),
            "message": message,
        })
    return summary


def gitlab_node_problems(pods: Any, nodes: Any) -> str:
    """Describe GitLab pods on NotReady or unreachable nodes. Read-only."""
    down = set()
    for node in nodes if isinstance(nodes, list) else []:
        node = _as_dict(node)
        conditions = [_as_dict(c) for c in _as_dict(node.get("status")).get("conditions") or []]
        ready = next((_text(c.get("status")) for c in conditions if c.get("type") == "Ready"), "")
        taints = {_text(_as_dict(t).get("key")) for t in _as_dict(node.get("spec")).get("taints") or []}
        if ready != "True" or taints & {"node.kubernetes.io/unreachable", "node.kubernetes.io/not-ready"}:
            down.add(_text(_as_dict(node.get("metadata")).get("name")))
    affected, names = [], set()
    for pod in pods if isinstance(pods, list) else []:
        pod = _as_dict(pod)
        node = _text(_as_dict(pod.get("spec")).get("nodeName"))
        phase = _text(_as_dict(pod.get("status")).get("phase"))
        if node in down and phase not in {"Succeeded", "Failed"}:
            meta = _as_dict(pod.get("metadata"))
            state = "Terminating" if meta.get("deletionTimestamp") else phase or "Unknown"
            affected.append(f"{_text(meta.get('name'))} ({state}) on node {node}")
            names.add(node)
    if not affected:
        return ""
    return (
        "OpenShift infrastructure is not ready. These GitLab pods are on NotReady or "
        f"unreachable nodes: {', '.join(affected)}. GitLab installation does not repair "
        "nodes or force-delete pods. Ask a cluster administrator to inspect "
        f"{', '.join(sorted(names))} with 'oc describe node <node>' and restore node health, "
        "then rerun."
    )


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


OBJECT_STORAGE_REQUIRED = (
    "GitLab chart 10.x needs object storage from an existing S3-compatible service. "
    "A persistent volume StorageClass does not replace S3, and GitLab does not deploy "
    "an object storage service."
)
BUCKET_NAME = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")


def _flag(value: Any, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _secret_text(secret: Any, key: str) -> str:
    encoded = _text(_as_dict(_as_dict(secret).get("data")).get(key))
    if not encoded:
        return ""
    try:
        return base64.b64decode(encoded).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return ""


def _load_yaml(text: str) -> dict:
    try:
        return _as_dict(yaml.safe_load(text)) if text else {}
    except yaml.YAMLError:
        return {}


def gitlab_s3_endpoint(endpoint: Any, legacy_port: Any = "", legacy_tls: Any = False) -> str:
    """Return scheme://host[:port], or "" when the value is not a usable S3 URL.

    A bare host is accepted only for older configurations that kept the port
    and TLS choice in separate variables.
    """
    text = _text(endpoint).rstrip("/")
    if not text:
        return ""
    if "://" not in text:
        port = _text(legacy_port)
        if not port:
            return ""
        if not re.search(r":[0-9]+$", text):
            text = f"{text}:{port}"
        text = ("https://" if _flag(legacy_tls) else "http://") + text
    try:
        parsed = urllib.parse.urlparse(text)
        port_number = parsed.port
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    if parsed.path or parsed.query or parsed.fragment or parsed.username:
        return ""
    host = parsed.hostname
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if parsed.scheme == "https" else 80
    suffix = f":{port_number}" if port_number and port_number != default_port else ""
    return f"{parsed.scheme}://{host}{suffix}"


def gitlab_existing_object_storage(existing: Any) -> dict[str, Any]:
    """Buckets and Secret references recorded in an existing GitLab CR."""
    chart = _as_dict(_as_dict(_as_dict(existing).get("spec")).get("chart"))
    values = _as_dict(chart.get("values"))
    global_values = _as_dict(values.get("global"))
    app_config = _as_dict(global_values.get("appConfig"))
    buckets = {}
    for key in ("artifacts", "lfs", "uploads", "packages", "backups"):
        buckets[key] = _text(_as_dict(app_config.get(key)).get("bucket"))
    buckets["tmp"] = _text(_as_dict(app_config.get("backups")).get("tmpBucket"))
    buckets["registry"] = _text(_as_dict(global_values.get("registry")).get("bucket"))
    toolbox = _as_dict(_as_dict(values.get("gitlab")).get("toolbox"))
    backup = _as_dict(_as_dict(toolbox.get("backups")).get("objectStorage"))
    refs = {
        "connection": _as_dict(_as_dict(app_config.get("object_store")).get("connection")),
        "registry": _as_dict(_as_dict(values.get("registry")).get("storage")),
        "backup": _as_dict(backup.get("config")),
    }
    found = {
        name: {"secret": _text(ref.get("secret")), "key": _text(ref.get("key"))}
        for name, ref in refs.items()
        if _text(ref.get("secret"))
    }
    custom_cas = _as_dict(global_values.get("certificates")).get("customCAs") or []
    return {
        "buckets": {key: value for key, value in buckets.items() if value},
        "refs": found,
        "ca_configmap": next((_text(ca["configMap"]) for ca in custom_cas if _is_s3_ca(ca)), S3_CA_CONFIGMAP),
        "secrets": [
            {
                "document": name,
                "name": found.get(name, {}).get("secret") or secret,
                "key": found.get(name, {}).get("key") or key,
            }
            for name, (secret, key) in OBJECT_SECRETS.items()
        ],
    }


OBJECT_SECRETS = {
    "connection": ("gitlab-object-storage", "connection"),
    "registry": ("gitlab-registry-storage", "config"),
    "backup": ("gitlab-backup-storage", "config"),
}


S3_CA_CONFIGMAP = "gitlab-s3-ca"
S3_CA_KEY = "s3-ca.crt"


def _is_s3_ca(entry: Any) -> bool:
    name = _text(_as_dict(entry).get("configMap"))
    return name == S3_CA_CONFIGMAP or name.startswith(S3_CA_CONFIGMAP + "-")


S3_SKIP_LIMIT = (
    "GitLab object storage (Rails and Workhorse) has no supported way to skip certificate "
    "verification and still verifies the S3 certificate. For a private or self-signed "
    "certificate, provide its CA in gitlab_install_object_storage_ca_cert."
)


def _s3_ca_problem(pem: str) -> str:
    if "PRIVATE KEY" in pem:
        return "The S3 CA certificate contains a private key. Provide only the public CA certificate."
    try:
        if "-----BEGIN CERTIFICATE-----" not in pem:
            raise ValueError(pem)
        ssl.create_default_context(cadata=pem)
    except (ValueError, ssl.SSLError):
        return ("The S3 CA certificate is not a valid PEM certificate. Provide the full text "
                "from -----BEGIN CERTIFICATE----- to -----END CERTIFICATE-----.")
    return ""


def _s3_tls_note(endpoint: str, verify: bool, ca: str, installed: bool = False) -> str:
    if not endpoint.startswith("https://"):
        return ""
    note = " The custom S3 CA certificate is trusted." if ca else ""
    if not verify:
        scope = ("Skipping S3 certificate verification applies to the bucket check. Installed "
                 "connection Secrets keep their own settings." if installed else
                 "Skipping S3 certificate verification for the bucket check, registry, and backups.")
        note += f" {scope} HTTPS stays enabled. {S3_SKIP_LIMIT}"
    return note


def _ini(text: str) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {key.strip(): value.strip() for key, value in pairs}


def _surviving_endpoint(registry: str, backup: str) -> str:
    """Endpoint recorded by a registry or backup Secret that still exists."""
    s3 = _as_dict(_load_yaml(registry).get("s3"))
    endpoint = _text(s3.get("regionendpoint") or s3.get("endpoint"))
    if endpoint:
        return gitlab_s3_endpoint(endpoint) or endpoint
    ini = _ini(backup)
    if ini.get("host_base"):
        scheme = "https" if _flag(ini.get("use_https"), True) else "http"
        return gitlab_s3_endpoint(f"{scheme}://{ini['host_base']}")
    return ""


USAGE_LISTS = ("deployments", "statefulsets", "jobs", "pods", "persistentvolumeclaims")
# Resources that can exist before any GitLab application component is created.
PRE_APP_WORKLOADS = ("gitlab-controller-manager", "gitlab-redis", "gitlab-minio", "gitlab-bucket-ensure",
                     "gitlab-postgres-check", "gitlab-shared-secrets", "gitlab-selfsigned-cert",
                     "gitlab-nginx-ingress")
MIGRATION_REQUIRED = ("An administrator must migrate the object storage outside ADO. "
                      "ADO left the installed connection unchanged.")


def _created(item: Any):
    try:
        return datetime.datetime.strptime(
            _text(_as_dict(_as_dict(item).get("metadata")).get("creationTimestamp")), "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None


def gitlab_usage(existing: Any, inventory: Any, postgres: Any = "") -> dict[str, str]:
    """Decide whether an installed GitLab can hold data.

    state is "unused" only with evidence that GitLab never started its application,
    "used" when it ran or has application resources, and "unknown" otherwise.
    inventory maps each name in USAGE_LISTS to a list of objects.
    """
    def verdict(state, reason):
        return {"state": state, "reason": reason}

    cr = _as_dict(existing)
    status = _as_dict(cr.get("status"))
    phase = _text(status.get("phase"))
    conditions = {_text(_as_dict(c).get("type")): _text(_as_dict(c).get("status"))
                  for c in status.get("conditions") or []}
    if phase.lower() in {"running", "ready"} or conditions.get("Available") == "True":
        return verdict("used", f"GitLab is running (phase {phase or 'unknown'}) and may hold data.")
    if _text(status.get("version")):
        return verdict("used", f"GitLab {_text(status.get('version'))} was already deployed and may hold data.")
    if phase.lower() != "preparing":
        return verdict("unknown", f"ADO cannot tell whether GitLab holds data in phase {phase or 'unknown'}.")

    lists = _as_dict(inventory)
    unreadable = [name for name in USAGE_LISTS if not isinstance(lists.get(name), list)]
    if unreadable:
        return verdict("unknown", f"ADO could not list {', '.join(unreadable)} to check whether GitLab holds data.")

    database = _text(postgres) or "gitlab-postgresql"
    allowed = (database, *PRE_APP_WORKLOADS)
    volumes = {database, "gitlab-redis", "gitlab-object-storage", "gitlab-minio"}
    found = []
    for kind in USAGE_LISTS:
        for item in lists[kind]:
            name = _text(_as_dict(_as_dict(item).get("metadata")).get("name"))
            known = name in volumes if kind == "persistentvolumeclaims" else any(
                name == prefix or name.startswith(prefix + "-") for prefix in allowed)
            if not known:
                found.append(name)
    if found:
        return verdict("used", f"The namespace has resources that may hold or use GitLab data: {', '.join(sorted(set(found))[:3])}.")

    values = _as_dict(_as_dict(_as_dict(cr.get("spec")).get("chart")).get("values"))
    host = _text(_as_dict(_as_dict(values.get("global")).get("psql")).get("host"))
    if host != database:
        return verdict("unknown", f"ADO cannot check whether database {host or '(unset)'} holds GitLab data.")
    for item in lists["persistentvolumeclaims"]:
        if _text(_as_dict(item.get("metadata")).get("name")) != database:
            continue
        volume_at, cr_at = _created(item), _created(cr)
        if not volume_at or not cr_at:
            return verdict("unknown", f"ADO cannot tell when database volume {database} was created.")
        if (cr_at - volume_at).total_seconds() > 3600:
            return verdict("unknown", f"Database volume {database} is older than this GitLab and may hold data.")
    return verdict("unused", "GitLab stopped before creating any application workloads or repository volumes.")


def gitlab_usage_inventory(lookups: Any) -> dict[str, list]:
    """Collect the readable lists from the usage lookups."""
    inventory = {}
    for lookup in lookups or []:
        items = _as_dict(_as_dict(lookup).get("json")).get("items")
        if int(lookup.get("status") or 0) == 200 and isinstance(items, list):
            inventory[_text(lookup.get("item")).rsplit("/", 1)[-1]] = _plain(items)
    return inventory


def gitlab_resolve_object_storage(params: Any) -> dict[str, Any]:
    """Decide how GitLab connects to existing S3-compatible storage.

    action is "configure" (write connection Secrets), "preserve" (keep the
    connection an installed GitLab already uses), or "replace" (point an unused
    GitLab at new connection Secrets and leave the old ones in place).
    """
    data = _as_dict(params)
    existing_cr = _as_dict(data.get("existing_cr"))
    installed = gitlab_existing_object_storage(existing_cr)
    refs = installed["refs"]
    requested_buckets = {
        key: _text(value)
        for key, value in _as_dict(data.get("buckets")).items()
        if key in CHART10_BUCKETS and _text(value)
    }
    result = {
        "ok": False,
        "action": "",
        "reason": "",
        "endpoint": "",
        "access_key": "",
        "secret_key": "",
        "region": _text(data.get("region")) or "us-east-1",
        "path_style": _flag(data.get("path_style"), True),
        "tls_verify": _flag(data.get("tls_verify"), True),
        "ca_cert": _text(data.get("ca_cert")) or _text(data.get("installed_ca_cert")),
        "write_ca": bool(_text(data.get("ca_cert"))),
        "ca_configmap": installed["ca_configmap"],
        "create_buckets": _flag(data.get("create_buckets")),
        "buckets": gitlab_required_buckets({**installed["buckets"], **requested_buckets}),
        "refs": refs,
        "secrets": installed["secrets"],
        "write": [],
        "check_buckets": True,
    }

    def fail(reason: str) -> dict[str, Any]:
        return {**result, "ok": False, "reason": reason, "access_key": "", "secret_key": ""}

    invalid = [name for name in requested_buckets.values() if not BUCKET_NAME.match(name)]
    if invalid:
        return fail(
            f"Invalid S3 bucket name: {', '.join(invalid)}. Use 3-63 lowercase letters, "
            "digits, dots, or hyphens."
        )

    if result["ca_cert"] and _s3_ca_problem(result["ca_cert"]):
        return fail(_s3_ca_problem(result["ca_cert"]))

    keep_existing = _flag(data.get("keep_existing"))
    replacement = _text(data.get("replacement")).lower()
    if replacement not in ("", "review", "replace"):
        return fail("gitlab_install_object_storage_replacement must be empty, review, or replace.")
    if replacement and keep_existing:
        return fail("Choose either keeping the installed object storage or replacing it, not both.")
    if keep_existing:
        raw_endpoint = endpoint = access = secret = ""
        requested_buckets = {}
        result["buckets"] = gitlab_required_buckets(installed["buckets"])
    else:
        raw_endpoint = _text(data.get("endpoint"))
        endpoint = gitlab_s3_endpoint(
            raw_endpoint, data.get("legacy_port"), data.get("legacy_tls")
        )
        access = _text(data.get("access_key"))
        secret = _text(data.get("secret_key"))
        if raw_endpoint and not endpoint:
            return fail(
                f"S3 endpoint '{raw_endpoint}' is not valid. Use a full URL such as "
                "https://s3.example.com or http://s3.example.com:9000."
            )

    targets = {item["document"]: item for item in installed["secrets"]}
    connection_ref = {"secret": targets["connection"]["name"], "key": targets["connection"]["key"]}
    current_text = _secret_text(data.get("connection_secret"), connection_ref["key"])

    # lookups: [{item: {document, name, key}, status, json}] from the read-only Secret reads.
    status, docs = {}, {}
    for lookup in data.get("lookups") or []:
        item = _as_dict(_as_dict(lookup).get("item"))
        name = _text(item.get("document"))
        if name not in targets or lookup.get("skipped"):
            continue
        status[name] = int(lookup.get("status") or 0)
        docs[name] = _secret_text(lookup.get("json"), targets[name]["key"])
        if status[name] not in (200, 404):
            return fail(
                f"Could not read object storage Secret {targets[name]['name']} "
                f"(HTTP {status[name]}). Check access to Secrets in the GitLab namespace, then rerun."
            )
        if status[name] == 200 and not docs[name] and not replacement:
            return fail(
                f"Object storage Secret {targets[name]['name']} has no usable key "
                f"'{targets[name]['key']}'. ADO does not overwrite it. Correct that Secret, then rerun."
            )
    if "connection" in status:
        current_text = docs["connection"]
    absent = [name for name in OBJECT_SECRETS if status.get(name) == 404]

    if replacement and existing_cr:
        missing = [label for label, value in (("endpoint URL", endpoint), ("access key", access),
                                              ("secret key", secret)) if not value]
        if missing:
            return fail(f"Replacement object storage is missing: {', '.join(missing)}.")
        current = _load_yaml(current_text)
        current_endpoint = gitlab_s3_endpoint(current.get("endpoint")) or _text(current.get("endpoint"))
        applied = (
            current_endpoint == endpoint
            and _text(current.get("aws_access_key_id")) == access
            and _text(current.get("aws_secret_access_key")) == secret
            and (_text(current.get("region")) or "us-east-1") == result["region"]
            and _flag(current.get("path_style"), True) == result["path_style"]
        )
        if applied:
            # A rerun after replacement keeps the connection already in use.
            for name, code in status.items():
                if code == 200 and not docs[name]:
                    return fail(f"Object storage Secret {targets[name]['name']} has no usable key "
                                f"'{targets[name]['key']}'. ADO does not overwrite it.")
        else:
            usage = gitlab_usage(existing_cr, data.get("inventory"), data.get("postgres_name"))
            if usage["state"] != "unused":
                return fail(f"Replacing GitLab object storage is not allowed. {usage['reason']} {MIGRATION_REQUIRED}")
            if replacement == "review":
                return fail("Replacement object storage was entered but not authorized. Authorize the "
                            "replacement (gitlab_install_object_storage_replacement: replace) or keep "
                            "the installed storage. ADO left the installed connection unchanged.")
            # New names keep the previous Secrets and CA in place. A retry reuses them.
            identity = "|".join([endpoint, result["region"], str(result["path_style"]), access,
                                 *sorted(result["buckets"].values())])
            suffix = hashlib.sha256(identity.encode()).hexdigest()[:8]
            new = [{"document": doc, "name": f"{name}-{suffix}", "key": key}
                   for doc, (name, key) in OBJECT_SECRETS.items()]
            ca = _text(data.get("ca_cert"))
            return {
                **result,
                "ok": True,
                "action": "replace",
                "reason": (
                    f"Replacing object storage {current_endpoint or connection_ref['secret']} with {endpoint}. "
                    f"{usage['reason']} Previous connection Secrets and data are left in place."
                    + _s3_tls_note(endpoint, result["tls_verify"], ca)
                ),
                "endpoint": endpoint,
                "access_key": access,
                "secret_key": secret,
                "ca_cert": ca,
                "ca_configmap": f"{S3_CA_CONFIGMAP}-{suffix}",
                "refs": {item["document"]: {"secret": item["name"], "key": item["key"]} for item in new},
                "secrets": new,
                "write": list(OBJECT_SECRETS),
            }

    if existing_cr and current_text:
        current = _load_yaml(current_text)
        if not current:
            return fail(
                f"Object storage Secret {connection_ref['secret']} does not contain a valid "
                "connection document. ADO does not overwrite it. Correct that Secret, then rerun."
            )
        current_raw = _text(current.get("endpoint"))
        current_endpoint = gitlab_s3_endpoint(current_raw) or current_raw
        # Older releases ignored the scheme and appended a separate port.
        legacy_endpoint = ""
        if raw_endpoint:
            legacy_endpoint = gitlab_s3_endpoint(
                raw_endpoint.split("://", 1)[-1], data.get("legacy_port"), data.get("legacy_tls")
            )
        if endpoint and endpoint != current_endpoint and legacy_endpoint != current_endpoint:
            return fail(
                f"Existing GitLab object storage endpoint is {current_raw or 'unset'}. "
                f"The requested value {endpoint} requires a migration. ADO does not "
                "migrate GitLab data automatically. Leave the S3 settings empty to keep "
                "the installed connection, or use Configure different object storage for an "
                "installation that never started."
            )
        for key, name in requested_buckets.items():
            # Older installs left buckets unset and used the chart defaults.
            old = installed["buckets"].get(key) or CHART10_BUCKETS[key]
            if old and old != name:
                return fail(
                    f"Existing GitLab {key} bucket is {old}. The requested value {name} "
                    "requires a migration. ADO does not migrate GitLab data automatically."
                )
        checkable = bool(
            gitlab_s3_endpoint(current_raw)
            and _text(current.get("aws_access_key_id"))
            and _text(current.get("aws_secret_access_key"))
        )
        if absent and not checkable and any(name in refs for name in absent):
            return fail(
                "Missing object storage Secret "
                f"{', '.join(targets[name]['name'] for name in absent)}. ADO cannot recreate it "
                "from this connection. Restore that Secret, then rerun."
            )
        note = "" if checkable else (
            " ADO did not test this connection because it has no explicit endpoint and static keys."
        )
        verify = result["tls_verify"] and _flag(_ini(docs.get("backup", "")).get("check_ssl_certificate"), True)
        note += _s3_tls_note(current_endpoint, verify, result["ca_cert"], installed=True)
        return {
            **result,
            "ok": True,
            "action": "preserve",
            "reason": (
                f"Keeping the installed GitLab object storage connection "
                f"({current_raw or connection_ref['secret']}).{note}"
            ),
            "check_buckets": checkable,
            "write": absent if checkable else [],
            "tls_verify": verify,
            "endpoint": current_endpoint,
            "access_key": _text(current.get("aws_access_key_id")),
            "secret_key": _text(current.get("aws_secret_access_key")),
            "region": _text(current.get("region")) or "us-east-1",
            "path_style": _flag(current.get("path_style"), True),
        }
    restore = bool(existing_cr) and status.get("connection") == 404
    if existing_cr and "connection" in refs and not restore:
        return fail(
            f"Existing GitLab uses object storage Secret {connection_ref['secret']}, "
            "which could not be read. Restore that Secret, then rerun."
        )
    if restore and "connection" in refs and (keep_existing or not (endpoint or access or secret)):
        return fail(
            f"The installed GitLab is missing object storage Secret {connection_ref['secret']}. "
            "Restore that Secret, or enter the S3 endpoint and keys GitLab used so ADO can "
            "recreate it."
        )
    if restore:
        # Only missing Secrets are written. Surviving settings bound the new values.
        previous = _surviving_endpoint(docs.get("registry", ""), docs.get("backup", ""))
        if endpoint and previous and endpoint != previous:
            return fail(
                f"Existing GitLab object storage endpoint is {previous}. "
                f"The requested value {endpoint} requires a migration. ADO does not "
                "migrate GitLab data automatically."
            )
        for key, name in requested_buckets.items():
            old = installed["buckets"].get(key)
            if old and old != name:
                return fail(
                    f"Existing GitLab {key} bucket is {old}. The requested value {name} "
                    "requires a migration. ADO does not migrate GitLab data automatically."
                )

    if keep_existing:
        return fail(
            "GitLab is set to keep the object storage of an installed GitLab, but no "
            "installed GitLab with object storage was found. "
            f"{OBJECT_STORAGE_REQUIRED} Turn off that option and enter S3 settings."
        )

    missing = [
        label
        for label, value in (
            ("endpoint URL", endpoint),
            ("access key", access),
            ("secret key", secret),
        )
        if not value
    ]
    if missing:
        chart = _text(data.get("chart_version"))
        required = OBJECT_STORAGE_REQUIRED
        if 0 < gitlab_chart_major(chart) < 10:
            required = (
                f"GitLab chart {chart} needs object storage from an existing S3-compatible "
                "service. ADO does not use the chart-bundled MinIO, and GitLab does not "
                "deploy an object storage service."
            )
        elif chart:
            required = f"Resolved GitLab chart {chart}. {OBJECT_STORAGE_REQUIRED}"
        return fail(
            f"{required} Missing: {', '.join(missing)}. "
            "Set gitlab_install_object_storage_endpoint, "
            "gitlab_install_object_storage_access_key, and "
            "gitlab_install_object_storage_secret_key."
        )
    return {
        **result,
        "ok": True,
        "action": "configure",
        "reason": (
            f"Recreating missing GitLab object storage Secrets for {endpoint}: "
            f"{', '.join(targets[name]['name'] for name in absent)}."
            if restore else f"GitLab will use existing S3-compatible storage at {endpoint}."
        ) + _s3_tls_note(endpoint, result["tls_verify"], result["ca_cert"]),
        "endpoint": endpoint,
        "access_key": access,
        "secret_key": secret,
        "refs": refs if restore else {},
        "secrets": installed["secrets"] if restore else gitlab_existing_object_storage({})["secrets"],
        "write": absent if restore else list(OBJECT_SECRETS),
    }


def gitlab_object_storage_secrets(connection: Any) -> dict[str, str]:
    """Render the Rails, registry, and backup connection documents."""
    data = _as_dict(connection)
    endpoint = _text(data.get("endpoint"))
    host = endpoint.split("://", 1)[-1]
    access = _text(data.get("access_key"))
    secret = _text(data.get("secret_key"))
    region = _text(data.get("region")) or "us-east-1"
    path_style = _flag(data.get("path_style"), True)
    bucket = gitlab_required_buckets(data.get("buckets"))["registry"]
    rails = {
        "provider": "AWS",
        "region": region,
        "aws_access_key_id": access,
        "aws_secret_access_key": secret,
        "endpoint": endpoint,
        "path_style": path_style,
    }
    registry = {
        "s3": {
            "v4auth": True,
            "region": region,
            "bucket": bucket,
            "accesskey": access,
            "secretkey": secret,
            "regionendpoint": endpoint,
            "pathstyle": path_style,
        }
    }
    if endpoint.startswith("https://") and not _flag(data.get("tls_verify"), True):
        # Supported by the registry S3 driver in charts 9.x and 10.x. Rails has no equivalent.
        registry["s3"]["skipverify"] = True
    backup = [
        "[default]",
        f"access_key = {access}",
        f"secret_key = {secret}",
        f"bucket_location = {region}",
        f"host_base = {host}",
        f"host_bucket = {host if path_style else '%(bucket)s.' + host}",
        f"use_https = {endpoint.startswith('https://')}",
    ]
    if not _flag(data.get("tls_verify"), True):
        backup.append("check_ssl_certificate = False")
    return {
        "connection": yaml.safe_dump(rails, sort_keys=False),
        "registry": yaml.safe_dump(registry, sort_keys=False),
        "backup": "\n".join(backup) + "\n",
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


# GitLab's required settings for PostgreSQL outside the Linux package.
# Sources: https://docs.gitlab.com/administration/postgresql/tune/ and, before
# GitLab 19.4, https://docs.gitlab.com/install/requirements/#postgresql-settings
# (first GitLab version, documented minimum max_connections, lowest statement_timeout in ms).
# Memory values are MiB. work_mem 8, maintenance_work_mem 64, shared_buffers 2048,
# and a statement_timeout of at most 60000 ms apply to every supported version.
POSTGRES_TUNING = (
    ((18, 0), 0, 1),
    ((18, 4), 400, 1),
    ((18, 6), 400, 15000),
)
POSTGRES_TUNED_VERSIONS = (16, 17, 18)
POSTGRES_SETTINGS = ("max_connections", "max_locks_per_transaction", "shared_buffers",
                     "work_mem", "maintenance_work_mem", "statement_timeout")
POSTGRES_MEMORY_SETTINGS = ("shared_buffers", "work_mem", "maintenance_work_mem")
POSTGRES_DEFAULT_REQUEST = 4096
POSTGRES_MIN_MEMORY = 1024
# Loading db/structure.sql in one transaction held about 28000 locks on GitLab 18.11
# and 24000 on 19.7. PostgreSQL sizes the lock table as
# max_locks_per_transaction * max_connections.
POSTGRES_LOCK_SLOTS = 100000
POSTGRES_RUN = "exec /usr/bin/run-postgresql"
POSTGRES_RUN_FALLBACK = "exec /usr/libexec/s2i/run"
POSTGRES_ARG0 = "run-postgresql"


def _number(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _quantity_mib(value: Any) -> int:
    """Convert a Kubernetes memory quantity such as 4Gi to MiB, or return 0."""
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(Ki|Mi|Gi|Ti|k|M|G|T|)", _text(value))
    if not match:
        return 0
    scale = {"Ki": 1024, "Mi": 2 ** 20, "Gi": 2 ** 30, "Ti": 2 ** 40, "k": 1e3, "M": 1e6,
             "G": 1e9, "T": 1e12, "": 1}[match.group(2)]
    return int(float(match.group(1)) * scale // 2 ** 20)


def _setting_value(name: str, value: Any):
    """Normalize a PostgreSQL setting to a count, KiB, or milliseconds. None when unreadable."""
    match = re.fullmatch(r"([0-9]+)\s*([A-Za-z]*)", _text(value) if value != 0 else "0")
    if not match:
        return None
    number, unit = int(match.group(1)), match.group(2)
    if name in POSTGRES_MEMORY_SETTINGS:
        scale = {"kB": 1, "MB": 1024, "GB": 1024 ** 2, "TB": 1024 ** 3}.get(unit)
    elif name == "statement_timeout":
        scale = {"": 1, "ms": 1, "s": 1000, "min": 60000, "h": 3600000}.get(unit)
    else:
        scale = 1 if not unit else None
    return number * scale if scale else None


def _memory_setting(mib: int) -> str:
    return f"{mib // 1024}GB" if mib % 1024 == 0 else f"{mib}MB"


def _gitlab_version(chart: Any):
    parts = _text(chart).split(".")
    major = gitlab_chart_major(chart)
    return (major + 9, _number(parts[1]) if len(parts) > 1 else 0) if major in POSTGRES_SUPPORT else None


def _pod_spec(workload: Any) -> dict:
    return _as_dict(_as_dict(_as_dict(_as_dict(workload).get("spec")).get("template")).get("spec"))


def _postgres_args(args: Any):
    """Split container args into ADO-managed settings and any other args."""
    items = [_text(a) for a in args or []]
    if items[:1] != [POSTGRES_ARG0]:
        return {}, items
    managed, other, index = {}, [], 1
    while index < len(items):
        name, value = ((items[index + 1] if index + 1 < len(items) else "").partition("="))[::2]
        if items[index] == "-c" and name in POSTGRES_SETTINGS:
            managed[name] = value
            index += 2
        else:
            other.append(items[index])
            index += 1
    return managed, other


def gitlab_postgres_tuning(params: Any) -> dict[str, Any]:
    """Plan PostgreSQL tuning for the ADO-managed Deployment.

    action "create": include the settings in the new Deployment.
    action "update": patch the existing Deployment, which restarts PostgreSQL once.
    action "none": the Deployment already has these settings.
    action "skip": ADO does not manage this database's configuration.
    """
    data = _as_dict(params)
    name = _text(data.get("name")) or "gitlab-postgresql"
    deployment = _plain(_as_dict(data.get("deployment")))
    existing = _as_dict(data.get("existing_cr"))

    def out(action, reason, **extra):
        return {"ok": bool(action), "action": action, "reason": reason, "settings": {}, "args": [],
                "resources": {}, "patch": {}, "warnings": [], **extra}

    def skip(why):
        return out("skip", f"ADO did not tune PostgreSQL {name}: {why} Configure it outside ADO "
                           "using https://docs.gitlab.com/administration/postgresql/tune/.")

    if not _flag(data.get("provision"), True):
        return skip("the database is externally managed.")
    if _flag(data.get("statefulset")):
        return skip("it runs as a StatefulSet from an earlier release.")
    host = gitlab_existing_cr_facts(existing)["postgres_host"]
    if host and host != name:
        return skip(f"the installed GitLab uses {host}.")

    containers = [_as_dict(c) for c in _pod_spec(deployment).get("containers") or []]
    container = next((c for c in containers if c.get("name") == "postgres"), {})
    image = _text(container.get("image")) if deployment else _text(data.get("image"))
    command = [_text(c) for c in container.get("command") or []]
    if deployment:
        meta = _as_dict(deployment.get("metadata"))
        if ("ado.infra/postgres-init-revision" not in _as_dict(meta.get("annotations"))
                or _as_dict(meta.get("labels")).get("app.kubernetes.io/name") != "gitlab-postgresql"):
            return skip("the Deployment was not created by ADO.")
        if len(command) != 3 or POSTGRES_RUN not in command[2]:
            return skip("its startup command was changed outside ADO.")
        if container.get("args") and _text(container["args"][0]) != POSTGRES_ARG0:
            return skip("its startup arguments were changed outside ADO.")

    version = _gitlab_version(data.get("chart_version"))
    server = gitlab_postgres_image_version(image)
    if not version:
        return skip(f"ADO has no tuning profile for chart {_text(data.get('chart_version'))}.")
    # Only the Red Hat image family (rhel9/postgresql-18, sclorg/postgresql-18-c9s)
    # provides /usr/bin/run-postgresql, which passes arguments on to postgres.
    repository = image.lower().split("@", 1)[0].rsplit("/", 1)[-1].split(":", 1)[0]
    if server not in POSTGRES_TUNED_VERSIONS or not re.match(r"postgresql-1[0-9](?:-|$)", repository):
        return skip(f"image {image} is not a recognized Red Hat postgresql-<version> image.")

    # Container memory: requested values, then the existing values, then the ADO default.
    resources = _plain(_as_dict(container.get("resources")))
    current = {kind: _text(_as_dict(resources.get(kind)).get("memory")) for kind in ("requests", "limits")}
    wanted = {}
    for kind, variable in (("requests", "memory_request"), ("limits", "memory_limit")):
        given = _text(data.get(variable))
        if given and not _quantity_mib(given):
            return out("", f"gitlab_install_postgres_{variable} value '{given}' is not a memory "
                           "quantity such as 4Gi or 4096Mi.")
        wanted[kind] = given or current[kind]
    request, limit = _quantity_mib(wanted["requests"]), _quantity_mib(wanted["limits"])
    if not request:
        request = min(POSTGRES_DEFAULT_REQUEST, limit) if limit else POSTGRES_DEFAULT_REQUEST
        wanted["requests"] = f"{request // 1024}Gi" if request % 1024 == 0 else f"{request}Mi"
    if limit and request > limit:
        return out("", f"PostgreSQL memory request {wanted['requests']} exceeds its limit {wanted['limits']}. "
                       "Adjust gitlab_install_postgres_memory_request and gitlab_install_postgres_memory_limit.")
    budget = limit or request
    if budget < POSTGRES_MIN_MEMORY:
        return out("", f"PostgreSQL has {budget}Mi of memory, and ADO needs at least 1Gi to tune it for GitLab. "
                       "Raise gitlab_install_postgres_memory_request or gitlab_install_postgres_memory_limit. "
                       "4Gi or more meets the GitLab minimums.")

    documented_connections, lowest_timeout = [row for row in POSTGRES_TUNING if row[0] <= version][-1][1:]
    # 25% of memory, raised to the 2GB GitLab minimum. Never more than half the
    # available memory or more than the memory reserved for the container.
    shared = min(max(2048, budget // 4), budget // 2, request)
    # GitLab's connection formula with chart defaults: 2 Puma workers x 14 and one
    # Sidekiq process x 31, doubled for the main and ci connection pools.
    demand = 2 * (max(1, _number(data.get("replicas"), 1)) * 2 * 14 + 31)
    target = max(documented_connections or 400, demand)
    # Allow about 5MiB of the remaining memory per connection.
    connections = max(min(target, (budget - shared) // 5), min(target, max(100, demand)))

    env = {_text(_as_dict(e).get("name")): _as_dict(e) for e in container.get("env") or []}
    # Keep larger values an administrator set through the image's environment variables.
    connections = max(connections, _number(_as_dict(env.get("POSTGRESQL_MAX_CONNECTIONS")).get("value")))
    manual_shared = (_setting_value("shared_buffers", _as_dict(env.get("POSTGRESQL_SHARED_BUFFERS")).get("value")) or 0) // 1024
    if manual_shared < budget:
        shared = max(shared, manual_shared)

    settings = {
        "max_connections": str(connections),
        "max_locks_per_transaction": "",
        "shared_buffers": _memory_setting(shared),
        "work_mem": "8MB",
        "maintenance_work_mem": "64MB",
        "statement_timeout": "60000",
    }
    overrides = data.get("settings") or {}
    if not isinstance(overrides, dict):
        return out("", "gitlab_install_postgres_settings must be a mapping of PostgreSQL settings.")
    for key, value in overrides.items():
        key, value = _text(key), _text(value) if value != 0 else "0"
        if key not in settings:
            return out("", f"gitlab_install_postgres_settings does not support '{key}'. "
                           f"Supported settings: {', '.join(POSTGRES_SETTINGS)}.")
        if _setting_value(key, value) is None or (key != "statement_timeout" and not _setting_value(key, value)):
            example = "512MB" if key in POSTGRES_MEMORY_SETTINGS else "60000" if key == "statement_timeout" else "400"
            return out("", f"gitlab_install_postgres_settings value '{value}' for {key} is not valid. "
                           f"Use a value such as {example}.")
        settings[key] = value
    connections = int(settings["max_connections"])
    if not settings["max_locks_per_transaction"]:
        settings["max_locks_per_transaction"] = str(max(256, -(-POSTGRES_LOCK_SLOTS // connections)))

    effective = {key: _setting_value(key, value) for key, value in settings.items()}
    if effective["shared_buffers"] >= budget * 1024:
        return out("", f"shared_buffers {settings['shared_buffers']} does not fit in {budget}Mi of PostgreSQL "
                       "container memory. Lower it or raise the memory settings.")
    warnings = []
    for key, minimum, label in (("shared_buffers", 2048 * 1024, "2GB"), ("max_connections", documented_connections, "400"),
                                ("work_mem", 8 * 1024, "8MB"), ("maintenance_work_mem", 64 * 1024, "64MB")):
        if effective[key] < minimum:
            warnings.append(f"{key} is {settings[key]}, below the GitLab minimum of {label}.")
    if not lowest_timeout <= effective["statement_timeout"] <= 60000:
        warnings.append(f"statement_timeout is {settings['statement_timeout']}, outside the GitLab range of "
                        f"{'15000 to ' if lowest_timeout > 1 else 'at most '}60000 ms.")
    if effective["max_locks_per_transaction"] * connections < 40000:
        warnings.append("max_locks_per_transaction x max_connections is below 40000, and loading the GitLab "
                        "schema can fail with 'out of shared memory'.")
    if warnings and not overrides:
        warnings.append("Raise gitlab_install_postgres_memory_request or gitlab_install_postgres_memory_limit "
                        "to 4Gi or more to meet the GitLab minimums.")

    for kind in ("requests", "limits"):
        if wanted[kind] and _quantity_mib(wanted[kind]) != _quantity_mib(current[kind]):
            resources[kind] = {**_as_dict(resources.get(kind)), "memory": wanted[kind]}

    managed, other = _postgres_args(container.get("args"))
    args = [POSTGRES_ARG0]
    for key in POSTGRES_SETTINGS:
        args += ["-c", f"{key}={settings[key]}"]
    args += other

    def source(variable):
        ref = _as_dict(_as_dict(_as_dict(env.get(variable)).get("valueFrom")).get("secretKeyRef"))
        return {"name": _text(ref.get("name")) or "gitlab-db-secret", "key": _text(ref.get("key")) or variable}

    summary = ", ".join(f"{key}={settings[key]}" for key in POSTGRES_SETTINGS)
    profile = f"GitLab {version[0]}.{version[1]} on PostgreSQL {server} with {budget}Mi of container memory"
    # One SHOW per setting. The prefix keeps Ansible from parsing the output as key=value data.
    show = " ".join(f"-c '\\echo SHOW {key}' -c 'SHOW {key}'" for key in POSTGRES_SETTINGS)
    plan = {"settings": settings, "args": args, "resources": resources, "warnings": warnings,
            "check_command": f"psql -X -w -At -v ON_ERROR_STOP=1 {show} > /tmp/shown 2> /tmp/error "
                             "|| { cat /tmp/error > /dev/termination-log; exit 1; }; "
                             "paste -d= - - < /tmp/shown > /dev/termination-log",
            "user": source("POSTGRESQL_USER"), "database": source("POSTGRESQL_DATABASE"),
            "password_ref": source("POSTGRESQL_PASSWORD")}
    if not deployment:
        return out("create", f"Tuning new PostgreSQL {name} for {profile}: {summary}.", **plan)

    script = re.sub(rf"({POSTGRES_RUN}|{POSTGRES_RUN_FALLBACK})[ \t]*$", r'\1 "$@"', command[2], flags=re.M)
    same = all(_setting_value(key, managed.get(key)) == effective[key] for key in POSTGRES_SETTINGS)
    if same and script == command[2] and resources == _as_dict(container.get("resources")):
        return out("none", f"PostgreSQL {name} already has the tuning for {profile}. No restart is needed.", **plan)

    container.update({"command": [*command[:2], script + "\n"], "args": args, "resources": resources})
    patch = {
        # Recreate stops the old server before the new one opens the same data directory.
        "spec": {"strategy": {"type": "Recreate", "rollingUpdate": None},
                 "template": {"spec": {"containers": containers}}},
    }
    return out("update", f"Updating PostgreSQL {name} for {profile}: {summary}. PostgreSQL restarts once. "
                         "Its volume, database, credentials, and Secret are kept.", patch=patch, **plan)


def gitlab_rollout_complete(deployment: Any) -> bool:
    """True when every replica of a Deployment or StatefulSet is updated and available."""
    item = _as_dict(deployment)
    spec, status = _as_dict(item.get("spec")), _as_dict(item.get("status"))
    wanted = _number(spec.get("replicas"), 1)
    ready = _number(status.get("availableReplicas", status.get("readyReplicas")))
    return (bool(item)
            and _number(status.get("observedGeneration")) >= _number(_as_dict(item.get("metadata")).get("generation"))
            and _number(status.get("updatedReplicas")) == wanted
            and _number(status.get("replicas")) == wanted
            and ready == wanted)


def gitlab_postgres_settings_check(output: Any, expected: Any) -> dict[str, Any]:
    """Compare SHOW output ("SHOW name=value" lines) with the planned settings."""
    shown = {}
    for line in _text(output).splitlines():
        key, sep, value = line.strip().removeprefix("SHOW ").partition("=")
        if sep:
            shown[key] = value.strip()
    wrong = [f"{key} is {shown.get(key) or 'unreadable'} but {value} was configured"
             for key, value in _as_dict(expected).items()
             if _setting_value(key, shown.get(key)) != _setting_value(key, value)]
    if wrong:
        return {"ok": False, "reason": "; ".join(wrong) + "."}
    return {"ok": True, "reason": ", ".join(f"{key}={shown[key]}" for key in _as_dict(expected))}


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
            "gitlab_gitaly_storage_plan": gitlab_gitaly_storage_plan,
            "gitlab_default_storage_class": gitlab_default_storage_class,
            "gitlab_tls_route_plan": gitlab_tls_route_plan,
            "gitlab_validate_chart_values": gitlab_validate_chart_values,
            "gitlab_build_cr": gitlab_build_cr,
            "gitlab_chart9_dependencies": gitlab_chart9_dependencies,
            "gitlab_postgres_plan": gitlab_postgres_plan,
            "gitlab_postgres_version_check": gitlab_postgres_version_check,
            "gitlab_postgres_tuning": gitlab_postgres_tuning,
            "gitlab_postgres_settings_check": gitlab_postgres_settings_check,
            "gitlab_rollout_complete": gitlab_rollout_complete,
            "gitlab_sanitize_pod_status": gitlab_sanitize_pod_status,
            "gitlab_node_problems": gitlab_node_problems,
            "gitlab_existing_cr_facts": gitlab_existing_cr_facts,
            "gitlab_s3_endpoint": gitlab_s3_endpoint,
            "gitlab_existing_object_storage": gitlab_existing_object_storage,
            "gitlab_resolve_object_storage": gitlab_resolve_object_storage,
            "gitlab_usage_inventory": gitlab_usage_inventory,
            "gitlab_object_storage_secrets": gitlab_object_storage_secrets,
            "gitlab_existing_migration_conflict": gitlab_existing_migration_conflict,
        }
