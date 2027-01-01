"""Overlay preflight component_config into generated group_vars (invoked by Ansible)."""
from __future__ import annotations

import base64
import binascii
import copy
import json
import os
import re
import shutil
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preflight_oidc  # noqa: E402  (shared OIDC rules; same file the pre-generation check runs)
import rhbk_ldap_federation  # noqa: E402  (RHBK LDAP federation ldap_config builder)


class NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


class QuotedString(str):
    pass


def quoted_string_representer(dumper, data):
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style='"')


NoAliasDumper.add_representer(QuotedString, quoted_string_representer)

preflight_file = Path(os.environ["ADO_PREFLIGHT_JSON"])
env_dir = Path(os.environ["ADO_ENV_DIR"])
selected_components = set(json.loads(os.environ["ADO_SELECTED_COMPONENTS"]))

preflight = json.loads(preflight_file.read_text())

# OpenShift route hosts inherit openshift.apps_domain unless hostname_manual.
APP_ROUTE_PREFIXES = {
    "aap": "aap-aap",
    "grafana": "grafana",
    "zabbix": "zabbix",
    "rhbk": "keycloak",
    "gitlab": "gitlab",
    "bookstack": "bookstack",
    "netbox": "netbox-netbox",
    "quay": "quay",
    "minio": "minio",
    "devspaces": "devspaces",
    "eck": "kibana",
    "elastic": "kibana",
    "kafka": "kafka",
    "gitops": "openshift-gitops-server-openshift-gitops",
    "acs": "central",
}


def _derive_apps_domain_from_infrastructure(domain):
    d = str(domain or "").strip().strip(".")
    if not d:
        return ""
    if d.startswith("apps."):
        return d
    return f"apps.{d}"


def _derived_hosts_for_component(data, component, apps):
    out = {}
    domain = str(apps or "").strip().strip(".")
    if not domain:
        return out
    if component == "dev_hub":
        instance = (
            str(
                ((data.get("component_config") or {}).get("dev_hub") or {}).get(
                    "instance_name"
                )
                or "devhub"
            ).strip()
            or "devhub"
        )
        out["hostname"] = f"backstage-{instance}-rhdh.{domain}"
        return out
    prefix = APP_ROUTE_PREFIXES.get(component)
    if prefix:
        out["hostname"] = f"{prefix}.{domain}"
    if component == "bookstack" and out.get("hostname"):
        out["route_host"] = out["hostname"]
    if component == "minio":
        row = (data.get("component_config") or {}).get("minio") or {}
        ns = str(row.get("namespace") or row.get("name_space") or "minio").strip() or "minio"
        out["console_hostname"] = f"minio-console-{ns}.{domain}"
        out["api_hostname"] = f"minio-api-{ns}.{domain}"
    return out


def stamp_derived_manual_flags(data):
    """Keep typed apps-domain / hostname overrides without requiring the flag first."""
    openshift = data.get("openshift")
    if not isinstance(openshift, dict):
        openshift = {}
        data["openshift"] = openshift
    derived = _derive_apps_domain_from_infrastructure(data.get("domain"))
    current = str(openshift.get("apps_domain") or "").strip().strip(".")
    if (
        openshift.get("apps_domain_manual") is not True
        and derived
        and current
        and current != derived
    ):
        openshift["apps_domain_manual"] = True
    apps = current or derived
    cfg = data.get("component_config") or {}
    if not apps or not isinstance(cfg, dict):
        return
    for component, row in cfg.items():
        if not isinstance(row, dict) or row.get("hostname_manual") is True:
            continue
        derived_map = _derived_hosts_for_component(data, component, apps)
        if any(
            str(row.get(key) or "").strip()
            and str(row.get(key)).strip() != value
            for key, value in derived_map.items()
        ):
            row["hostname_manual"] = True


def fill_derived_apps_domain(data):
    openshift = data.get("openshift")
    if not isinstance(openshift, dict):
        openshift = {}
        data["openshift"] = openshift
    if openshift.get("apps_domain_manual") is True:
        return
    derived = _derive_apps_domain_from_infrastructure(data.get("domain"))
    if derived:
        openshift["apps_domain"] = derived


def _apps_domain(data):
    stamp_derived_manual_flags(data)
    fill_derived_apps_domain(data)
    apps = str(((data.get("openshift") or {}).get("apps_domain")) or "").strip().strip(
        "."
    )
    if apps:
        return apps
    return _derive_apps_domain_from_infrastructure(data.get("domain"))


def fill_derived_route_hostnames(data, selected=None):
    apps = _apps_domain(data)
    if not apps:
        return
    cfg = data.get("component_config") or {}
    data["component_config"] = cfg
    wanted = set(selected or [])
    if not wanted:
        wanted = set(cfg.keys())
    for component, prefix in APP_ROUTE_PREFIXES.items():
        if wanted and component not in wanted:
            continue
        row = cfg.get(component)
        if not isinstance(row, dict):
            if component not in wanted:
                continue
            row = {}
            cfg[component] = row
        if row.get("hostname_manual") is True:
            continue
        derived = f"{prefix}.{apps}"
        row["hostname"] = derived
        if component == "bookstack":
            row["route_host"] = derived
        if component == "minio":
            ns = (
                str(row.get("namespace") or row.get("name_space") or "minio").strip()
                or "minio"
            )
            row["console_hostname"] = f"minio-console-{ns}.{apps}"
            row["api_hostname"] = f"minio-api-{ns}.{apps}"
    aap_on_ocp = "aap" in wanted or str(
        ((data.get("pre_installs") or {}).get("aap") or {}).get("install_target") or ""
    ) == "openshift" or str(
        ((cfg.get("aap") or {}).get("install_target") or "")
    ) == "openshift"
    if aap_on_ocp:
        aap = cfg.get("aap")
        if not isinstance(aap, dict):
            aap = {}
            cfg["aap"] = aap
        if aap.get("hostname_manual") is not True:
            aap["hostname"] = f"aap-aap.{apps}"
    if "acs" in wanted:
        acs = cfg.get("acs")
        if not isinstance(acs, dict):
            acs = {}
            cfg["acs"] = acs
        if acs.get("hostname_manual") is not True:
            acs["hostname"] = f"central.{apps}"


fill_derived_route_hostnames(preflight, selected_components)

APP_ROUTE_NAMESPACES = {
    "grafana": ["grafana"],
    "gitlab": ["gitlab-system"],
    "rhbk": ["rhbk"],
    "quay": ["quay-enterprise"],
    "kafka": ["amq-streams", "kafka"],
    "elastic": ["elastic-system"],
    "bookstack": ["bookstack"],
    "netbox": ["netbox"],
    "dev_hub": ["backstage"],
    "zabbix": ["zabbix"],
    "acs": ["stackrox"],
    "aap": ["aap"],
    "minio": ["minio"],
    "pega": ["pega"],
    "devspaces": ["openshift-devspaces"],
    "acm": ["open-cluster-management"],
    "mtv": ["openshift-mtv"],
    "389ds": ["dirsrv"],
    "gitops": ["openshift-gitops"],
}

# Ingress UI lives under component_config.cert_manager; ensure overlay + JTs run.
_cm = (preflight.get("component_config") or {}).get("cert_manager") or {}
if str(_cm.get("update_default_ingress", "")).lower() in ("1", "true", "yes", "on"):
    selected_components.add("cert_manager")

# Same OIDC rules as the form. The role also runs preflight_oidc.py before any
# component vars are generated; this keeps a direct overlay run honest too.
_oidc_errors = preflight_oidc.validate_preflight_oidc(preflight, selected_components)
if _oidc_errors:
    raise SystemExit(
        "Preflight OIDC validation failed; nothing was generated.\n"
        + preflight_oidc.format_errors(_oidc_errors)
    )


def is_secret_key(key):
    k = str(key or "").lower()
    # Names of Kubernetes Secrets (not credential values).
    if k in {"hub_s3_secret", "hub_azure_secret", "database_secret"}:
        return False
    # Application Token Mapper definitions are public form data, not credentials.
    if k in {"application_token_mappers"}:
        return False
    return any(
        x in k
        for x in [
            "password",
            "token",
            "api_key",
            "access_key",
            "secret",
            "vault",
            "credential",
            "tls_key",
            "tls_crt",
            "activation_key",
            "manifest_content",
        ]
    )


def load_yaml(path):
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text()) or {}
    return data if isinstance(data, dict) else {}


def write_yaml(path, data, mode="0644"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\n" + yaml.dump(data, Dumper=NoAliasDumper, sort_keys=False, width=1000))
    path.chmod(int(mode, 8))


def first_present(*values):
    for value in values:
        if value is not None and value != "":
            return value
    return None


def fail_missing_password(component, preflight_field):
    """Stop generation when a required password was not supplied.

    There is deliberately no fallback password: the user must set one in the
    bootstrap (preflight form/JSON) so no well-known credential is ever generated.
    """
    raise SystemExit(
        f"{component}: no password was provided. "
        f"Set a password in preflight ({preflight_field}); "
        "there is no default password."
    )


def _deep_merge_dict(base, overlay):
    """Recursive dict merge; overlay wins on scalar conflicts."""
    if not isinstance(base, dict):
        base = {}
    out = copy.deepcopy(base)
    if not isinstance(overlay, dict):
        return out
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge_dict(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def normalize_platform_manifest_overrides_for_aap_utilities(overrides):
    """Nest Platform CR fields under ``spec`` for infra.aap_utilities merge.

    ``infra.aap_utilities.aap_ocp_install`` 3.5.0 combines
    ``platform_manifest_overrides`` at the AnsibleAutomationPlatform *document*
    root (sibling of apiVersion/kind/metadata/spec) — see
    ``roles/aap_ocp_install/tasks/build-platform-cr.yml``.

    AAP Operator 2.7 CRD only accepts ``database`` under ``spec.database``.
    Passing ``{database: {...}}`` therefore lands as a pruned root field and
    never reaches the Operator. Pass ``{spec: {database: {...}}}`` instead.
    Legacy top-level ``database`` keys are lifted into ``spec.database``.
    """
    if not isinstance(overrides, dict):
        return {}
    out = copy.deepcopy(overrides)
    spec = out.get("spec") if isinstance(out.get("spec"), dict) else {}
    spec = copy.deepcopy(spec)
    legacy_db = out.pop("database", None)
    if isinstance(legacy_db, dict):
        existing_db = (
            spec.get("database") if isinstance(spec.get("database"), dict) else {}
        )
        spec["database"] = _deep_merge_dict(existing_db, legacy_db)
    if spec:
        out["spec"] = spec
    return out


def openshift_oidc_requested():
    """True when the form asked for OpenShift OAuth against Keycloak/RHBK."""
    return preflight_oidc.openshift_oidc_requested(preflight, selected_components)


def resolve_openshift_oidc_client_id(rhbk_config):
    """OpenShift OIDC client id or "" (explicit OpenShift client only; see preflight_oidc)."""
    return preflight_oidc.resolve_openshift_oidc_client_id(preflight, rhbk_config or {})


def fail_openshift_oidc_client_missing():
    raise SystemExit(preflight_oidc.openshift_oidc_client_missing_message())


def merge_shared_aws_vault(values):
    aws_path = env_dir / "vault_aws.yml"
    aws_data = load_yaml(aws_path)
    changed = False
    combined = {
        str(key): value
        for key, value in (values or {}).items()
        if value is not None
    }
    access_key = first_present(
        combined.get("access_key_id"),
        combined.get("awspca_access_key_id"),
    )
    secret_key = first_present(
        combined.get("secret_access_key"),
        combined.get("awspca_secret_access_key"),
    )
    session_token = combined.get("session_token")
    if access_key is not None:
        aws_data["vault_aws_access_key_id"] = str(access_key)
        changed = True
    if secret_key is not None:
        aws_data["vault_aws_secret_access_key"] = str(secret_key)
        changed = True
    if session_token is not None:
        aws_data["vault_aws_session_token"] = str(session_token)
        changed = True
    if changed:
        write_yaml(aws_path, aws_data, "0600")


def strip_host(value):
    raw = str(value or "").strip()
    if not raw:
        return ""
    return (
        raw.replace("https://", "")
        .replace("http://", "")
        .split("/", maxsplit=1)[0]
        .strip()
    )


# Standalone / RHEL-install-only keys that must never land in OpenShift group_vars.
_STANDALONE_DERIVED_KEYS = {
    "grafana": (
        "install_grafana_hostname",
        "install_grafana_standalone_hostname",
        "install_grafana_rpm_path",
        "install_grafana_rpm_url",
        "install_grafana_rhn_org_id",
        "install_grafana_rhn_activation_key",
        "grafana_rpm_path",
        "grafana_rpm_url",
    ),
    "gitlab": (
        "install_gitlab_hostname",
        "install_gitlab_standalone_hostname",
        "install_gitlab_external_url",
        "gitlab_external_url",
        "install_gitlab_edition",
        "gitlab_edition",
        "install_gitlab_rpm_path",
        "gitlab_rpm_path",
        "install_gitlab_rpm_url",
        "gitlab_rpm_url",
        "install_gitlab_rhn_org_id",
        "gitlab_rhn_org_id",
        "install_gitlab_rhn_activation_key",
        "gitlab_tls_crt",
        "gitlab_tls_key",
    ),
    "rhbk": (
        "rhbk_standalone_hostname",
        "install_rhbk_standalone_hostname",
        "rhbk_standalone_zip",
        "rhbk_standalone_zip_url",
        "rhbk_standalone_zip_source",
        "rhbk_standalone_zip_git_repo",
        "rhbk_standalone_zip_git_path",
        "rhbk_standalone_zip_git_branch",
        "install_rhbk_standalone_zip_source",
        "install_rhbk_standalone_zip_git_repo",
        "install_rhbk_standalone_zip_git_path",
        "install_rhbk_standalone_zip_git_branch",
        "rhbk_standalone_tls_crt",
        "rhbk_standalone_tls_key",
        "rhbk_standalone_https_enabled",
        "install_rhbk_standalone_https_enabled",
        "install_rhbk_standalone_http_port",
        "install_rhbk_standalone_https_port",
        "install_rhbk_standalone_http_enabled",
    ),
}


def pop_all_standalone_keys(mapping):
    """Remove every standalone_* key from a dict (in place)."""
    if not isinstance(mapping, dict):
        return
    for key in list(mapping.keys()):
        if str(key).startswith("standalone_"):
            mapping.pop(key, None)


def purge_standalone_install_vars(vars_data, component):
    """
    OpenShift installs must not carry RHEL/standalone install fields.
    Purge top-level, components_env, and component_config.
    """
    pop_all_standalone_keys(vars_data)
    for key in _STANDALONE_DERIVED_KEYS.get(component, ()):
        vars_data.pop(key, None)
    env_block = (vars_data.get("components_env") or {}).get(component)
    if isinstance(env_block, dict):
        pop_all_standalone_keys(env_block)
        for key in _STANDALONE_DERIVED_KEYS.get(component, ()):
            env_block.pop(key, None)
    cfg_block = (vars_data.get("component_config") or {}).get(component)
    if isinstance(cfg_block, dict):
        pop_all_standalone_keys(cfg_block)
        for key in _STANDALONE_DERIVED_KEYS.get(component, ()):
            cfg_block.pop(key, None)


def effective_storage_class(preflight, storage_value):
    """Return the StorageClass the user set in preflight (trimmed).

    Do not remap or drop values based on cluster name or CSI brand — customers
    set the class that exists in *their* cluster. Returning empty here used to
    wipe ``storage`` from group_vars and break ACS/Quay PVC applies.
    """
    del preflight  # API kept for call sites; unused on purpose.
    return str(storage_value or "").strip()


def rhbk_selected_in_preflight(preflight):
    components = {str(x).strip().lower() for x in (preflight.get("components") or [])}
    openshift_apps = {
        str(x).strip().lower()
        for x in ((preflight.get("component_apps") or {}).get("openshift") or [])
    }
    return "rhbk" in components or "rhbk" in openshift_apps or "all" in components


def apply_storage_var(vars_data, component, preflight, storage_value, vars_data_changed):
    storage = effective_storage_class(preflight, storage_value)
    if not storage:
        return vars_data_changed
    vars_data["storage"] = storage
    vars_data.setdefault("components_env", {}).setdefault(component, {})
    vars_data["components_env"][component]["storage"] = storage
    if component == "gitlab":
        vars_data["gitlab_install_storage_class"] = storage
        vars_data["storage_class"] = storage
        vars_data["components_env"][component]["storage_class"] = storage
    return True


def rhbk_oidc_issuer_url(preflight, vars_data=None):
    """Build https://<keycloak-host>/realms/<realm> from this run's RHBK values.

    Prefers the preflight RHBK hostname/realm so leftover ``ocp_rhbk_*`` from an
    earlier generate cannot point Grafana (or other app OIDC) at a different
    Keycloak. Does not invent a realm name when realm is blank.
    """
    vars_data = vars_data or {}
    rhbk_cfg = (preflight.get("component_config") or {}).get("rhbk") or {}
    apps_domain = str(((preflight.get("openshift") or {}).get("apps_domain")) or "").strip()
    host = first_present(
        rhbk_cfg.get("hostname"),
        rhbk_cfg.get("rhbk_hostname"),
        rhbk_cfg.get("ocp_rhbk_hostname"),
        vars_data.get("rhbk_hostname"),
        vars_data.get("ocp_rhbk_hostname"),
        f"keycloak.{apps_domain}" if apps_domain else None,
    )
    realm = first_present(
        rhbk_cfg.get("realm"),
        rhbk_cfg.get("rhbk_realm"),
        rhbk_cfg.get("ocp_rhbk_realm"),
        vars_data.get("rhbk_realm"),
        vars_data.get("ocp_rhbk_realm"),
    )
    host_clean = strip_host(host)
    if not host_clean or not realm:
        return None, str(realm or "")
    return f"https://{host_clean}/realms/{realm}", str(realm)


GRAFANA_BUILTIN_DASHBOARDS = (
    {
        "id": "devspaces-inventory",
        "folder_names": ["Applications"],
        "file": "devspaces-inventory.json.j2",
    },
    {
        "id": "devspaces-overview",
        "folder_names": ["Applications"],
        "file": "devspaces-overview.json.j2",
    },
    {
        "id": "devspaces-workspace-detail",
        "folder_names": ["Applications"],
        "file": "devspaces-workspace-detail.json.j2",
    },
    {
        "id": "keycloak-metrics",
        "folder_names": ["Applications"],
        "file": "keycloak-metrics.json.j2",
    },
    {
        "id": "rhacs-cve-report",
        "folder_names": ["Security"],
        "file": "rhacs-cve-report.json",
    },
    {
        "id": "acm-clusters-overview",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "acm-clusters-overview.json.j2",
    },
    {
        "id": "acm-resource-optimization-cluster",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "acm-resource-optimization-cluster.json.j2",
    },
    {
        "id": "acm-right-sizing-namespace",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "acm-right-sizing-namespace.json.j2",
    },
    {
        "id": "alert-analysis",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "alert-analysis.json.j2",
    },
    {
        "id": "cert-manager-expiry",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "cert-manager-expiry.json.j2",
    },
    {
        "id": "kubernetes-compute-resources-cluster",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "kubernetes-compute-resources-cluster.json.j2",
    },
    {
        "id": "kubernetes-compute-resources-node-pods",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "kubernetes-compute-resources-node-pods.json.j2",
    },
    {
        "id": "kubernetes-etcd-cluster",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "kubernetes-etcd-cluster.json.j2",
    },
    {
        "id": "openshift-api-monitoring",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "openshift-api-monitoring.json.j2",
    },
    {
        "id": "openshift-cluster-details",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "openshift-cluster-details.json.j2",
    },
    {
        "id": "openshift-cluster-health",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "openshift_cluster_health.json.j2",
    },
    {
        "id": "openshift-cluster-metrics",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "openshift-cluster-metrics.json.j2",
    },
    {
        "id": "openshift-cluster-resource-overview",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "openshift-cluster-resource-overview.json.j2",
    },
    {
        "id": "openshift-k8s-dashboard",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "openshift-k8s-dashboard.json.j2",
    },
    {
        "id": "openshift-node-full-exporter",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "openshift-node-full-exporter.json.j2",
    },
    {
        "id": "openshift-projects",
        "folder_names": ["Infrastucture", "Infrastructure"],
        "file": "openshift-projects.json.j2",
    },
)


def env_label_suffix(env):
    e = str(env or "").strip().lower()
    if e == "dev":
        return "Dev"
    if e == "prod":
        return "Prod"
    if e:
        return e[0].upper() + e[1:]
    return "Lab"


def satellite_capsule_option_selected(preflight_data):
    opts = [
        str(item).lower()
        for item in (
            (preflight_data.get("component_options") or {}).get("satellite") or []
        )
    ]
    return "satellite_capsule_install" in opts


CAPSULE_INSTALL_VAR_KEYS = (
    "capsule_hostname",
    "capsule_install_deployment_version",
    "capsule_install_location",
    "capsule_install_org_id",
    "capsule_install_activation_key",
    "capsule_install_satellite_fqdn",
    "capsule_install_min_memory_size",
    "capsule_install_min_cpu_count",
    "capsule_install_min_pulp_size",
    "capsule_install_min_pgsql_size",
    "capsule_install_data_disk_min_size",
    "capsule_install_pulp_size",
    "capsule_install_pgsql_size",
    "capsule_install_data_device",
    "capsule_install_data_device_name",
    "capsule_install_vg_name",
    "capsule_install_req_dirs",
    "capsule_install_lifecycle_environments",
    "capsule_install_sync_wait_time",
    "capsule_install_setup_insights",
    "capsule_install_satellite_haproxy",
    "capsule_install_loadbalancer_fqdn",
    "capsule_install_loadbalancer_activation_key",
    "capsule_install_admin_username",
    "capsule_install_admin_password",
    "capsule_install_selinux_state",
    "capsule_install_scenario",
)


def as_bool(value, default=True):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def normalize_virt_self_service(raw):
    """Turn component_config.openshift_virt.self_service into the policy the
    "ADO | Create VM - Self Service" template enforces.

    Only approved names and defaults are kept. A disabled or empty policy is
    written as enabled=false so the Self Service template is not generated.
    """
    raw = raw if isinstance(raw, dict) else {}

    def text(value):
        return "" if value is None else str(value).strip()

    images = []
    seen_images = set()
    for item in raw.get("images") or []:
        item = item if isinstance(item, dict) else {"id": item}
        image_id = text(item.get("id"))
        preference = text(item.get("preference"))
        if not preference:
            match = re.match(r"^rhel[-_.]?(\d+)", image_id, re.IGNORECASE)
            preference = "rhel." + match.group(1) if match else ""
        if not image_id or not preference or image_id in seen_images:
            continue
        seen_images.add(image_id)
        images.append(
            {
                "id": image_id,
                "label": text(item.get("label")) or image_id,
                "preference": preference,
            }
        )

    sizes = []
    seen_sizes = set()
    for item in raw.get("sizes") or []:
        item = item if isinstance(item, dict) else {}
        label = text(item.get("label"))
        instance_type = text(item.get("instance_type"))
        if (
            not label
            or not instance_type
            or instance_type == "custom"
            or label in seen_sizes
        ):
            continue
        seen_sizes.add(label)
        sizes.append({"label": label, "instance_type": instance_type})

    namespaces = []
    for item in raw.get("namespaces") or []:
        name = text(item)
        if name and name not in namespaces:
            namespaces.append(name)

    raw_defaults = raw.get("defaults") if isinstance(raw.get("defaults"), dict) else {}
    defaults = {
        key: text(raw_defaults.get(key))
        for key in (
            "storage_class",
            "network_mode",
            "multus_network_name",
            "root_disk_size",
            "source_namespace",
            "cloud_user",
            "ssh_public_key",
        )
    }
    defaults["network_mode"] = defaults["network_mode"] or "masquerade"
    defaults["source_namespace"] = (
        defaults["source_namespace"] or "openshift-virtualization-os-images"
    )
    defaults["cloud_user"] = defaults["cloud_user"] or "cloud-user"

    enabled = as_bool(raw.get("enabled"), False) and bool(
        images and sizes and namespaces
    )
    return {
        "enabled": enabled,
        "images": images,
        "sizes": sizes,
        "namespaces": namespaces,
        "defaults": defaults,
    }


install_aap = as_bool(
    (preflight.get("pre_installs") or {}).get("install_aap"),
    False,
)
attach_aap_license = as_bool(
    (preflight.get("pre_installs") or {}).get("attach_aap_license"),
    False,
) or as_bool(
    ((preflight.get("pre_installs") or {}).get("aap") or {}).get("license_only"),
    False,
) or as_bool(
    ((preflight.get("component_config") or {}).get("aap") or {}).get("license_only"),
    False,
)
# install_during_bootstrap alone must not mean full operator install when
# attach/license_only is set (UI sets both for license-only attach).
if (
    not install_aap
    and not attach_aap_license
    and as_bool(
        ((preflight.get("component_config") or {}).get("aap") or {}).get(
            "install_during_bootstrap"
        ),
        False,
    )
):
    install_aap = True
if install_aap or attach_aap_license:
    selected_components.add("aap")
    # License-only / attach must still have a component_config.aap block so
    # merge_component runs (hostname, RHN, license_mode).
    preflight.setdefault("component_config", {})
    aap_cfg = preflight["component_config"].setdefault("aap", {})
    pre_aap = ((preflight.get("pre_installs") or {}).get("aap") or {})
    preflight_aap = preflight.get("aap") or {}
    if install_aap:
        aap_cfg["install_during_bootstrap"] = True
    if attach_aap_license and not install_aap:
        aap_cfg["install_during_bootstrap"] = True
        aap_cfg["license_only"] = True
    for key in (
        "license_mode",
        "subscription_manifest_file",
        "subscription_manifest_content_base64",
        "subscription_manifest_encoding",
        "rhn_username",
        "rhn_password",
        "rhn_subscription_id",
        "rhn_client_id",
        "rhn_client_secret",
        "admin_password",
        "hostname",
        "namespace",
    ):
        if not aap_cfg.get(key) and pre_aap.get(key):
            aap_cfg[key] = pre_aap.get(key)
    # Attach/license-only: General tab aap.hostname / admin_password win over
    # stale Install AAP component_config host fields.
    if attach_aap_license and not install_aap:
        if preflight_aap.get("hostname"):
            aap_cfg["hostname"] = preflight_aap.get("hostname")
        if preflight_aap.get("admin_password"):
            aap_cfg["admin_password"] = preflight_aap.get("admin_password")
    else:
        if not aap_cfg.get("hostname") and preflight_aap.get("hostname"):
            aap_cfg["hostname"] = preflight_aap.get("hostname")
        if not aap_cfg.get("admin_password") and preflight_aap.get("admin_password"):
            aap_cfg["admin_password"] = preflight_aap.get("admin_password")

aap_version_dotted = {"24": "2.4", "25": "2.5", "26": "2.6", "27": "2.7"}
aap_version_number = {"2.4": "24", "2.5": "25", "2.6": "26", "2.7": "27"}


def aap_dotted_version(*values, default="2.7"):
    for value in values:
        if value is None or value == "":
            continue
        text = str(value).strip()
        if text in aap_version_dotted:
            return aap_version_dotted[text]
        if text in aap_version_number:
            return text
    return default


jinja_open = "{" + "{"
jinja_close = "}" + "}"


def vault_ref(name):
    return QuotedString(jinja_open + " " + name + " " + jinja_close)


def grafana_literal_secret(value):
    """Return a plaintext Grafana secret, or '' when empty or already a vault ref."""
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if (text.startswith("'") and text.endswith("'")) or (
        text.startswith('"') and text.endswith('"')
    ):
        text = text[1:-1].strip()
    if not text or "{{" in text or text.startswith("vault_"):
        return ""
    return text


def route_grafana_nested_secrets(vars_data, vault_data):
    """Move nested Grafana credentials out of vars_grafana.yml.

    Overlay treats nested dicts such as oidc and datasources as public values,
    so client secrets and Prometheus bearer tokens were copied into
    component_config, components_env and top-level aliases. Vault those
    literals and leave only ``{{ vault_grafana_* }}`` references in vars.
    """
    if not isinstance(vars_data, dict) or not isinstance(vault_data, dict):
        return False
    changed = False

    def store(vault_key, secret):
        vault_data[vault_key] = QuotedString(secret)
        return vault_ref(vault_key)

    def route_field(block, key, vault_key):
        nonlocal changed
        if not isinstance(block, dict) or key not in block:
            return
        secret = grafana_literal_secret(block.get(key))
        if not secret:
            return
        block[key] = store(vault_key, secret)
        changed = True

    def route_oidc(block):
        if not isinstance(block, dict):
            return
        if "admin_password" in block:
            block.pop("admin_password", None)
            nonlocal changed
            changed = True
        route_field(block, "client_secret", "vault_grafana_oidc_client_secret")

    def route_email(block):
        if not isinstance(block, dict):
            return
        route_field(block, "password", "vault_grafana_smtp_password")
        route_field(block, "smtp_password", "vault_grafana_smtp_password")

    def route_datasources(items):
        if not isinstance(items, list):
            return
        for idx, item in enumerate(items):
            route_field(item, "bearer_token", f"vault_grafana_ds_{idx}_bearer_token")

    def route_grafana_block(block):
        if not isinstance(block, dict):
            return
        route_oidc(block.get("oidc"))
        route_email(block.get("email"))
        route_email(block.get("grafana_email"))
        route_datasources(block.get("datasources"))
        route_datasources(block.get("grafana_datasources"))
        route_field(block, "admin_password", "vault_grafana_admin_password")
        route_field(block, "api_key", "vault_grafana_api_key")
        route_field(block, "grafana_api_key", "vault_grafana_api_key")
        route_field(block, "postgres_password", "vault_grafana_postgres_password")
        route_field(block, "grafana_postgres_password", "vault_grafana_postgres_password")
        route_field(block, "grafana_admin_password", "vault_grafana_admin_password")
        route_field(
            block, "grafana_install_admin_password", "vault_grafana_admin_password"
        )

    route_grafana_block(vars_data)
    route_oidc(vars_data.get("oidc"))
    route_email(vars_data.get("email"))
    route_email(vars_data.get("grafana_email"))
    route_datasources(vars_data.get("datasources"))
    route_datasources(vars_data.get("grafana_datasources"))
    component_config = vars_data.get("component_config")
    if isinstance(component_config, dict):
        route_grafana_block(component_config.get("grafana"))
    components_env = vars_data.get("components_env")
    if isinstance(components_env, dict):
        route_grafana_block(components_env.get("grafana"))
    return changed


def sanitize_grafana_generated_secret_files():
    """Re-apply Grafana secret routing after later overlay passes rewrite vars."""
    vars_path = env_dir / "vars_grafana.yml"
    vault_path = env_dir / "vault_grafana.yml"
    if not vars_path.exists():
        return
    vars_data = load_yaml(vars_path)
    vault_data = load_yaml(vault_path)
    if route_grafana_nested_secrets(vars_data, vault_data):
        write_yaml(vars_path, vars_data, "0644")
        write_yaml(vault_path, vault_data, "0600")


def playbook_file_ref(filename):
    return (
        jinja_open
        + " playbook_dir "
        + jinja_close
        + "/../../files/"
        + filename
    )


def safe_upload_filename(name, default_name):
    candidate = Path(str(name or default_name)).name
    candidate = re.sub(r"[^A-Za-z0-9._-]+", "-", candidate).strip(".-")
    return candidate or default_name


def write_repo_file_from_preflight(filename, content, default_name, encoding="base64"):
    project_dir = env_dir.parents[2] if len(env_dir.parents) >= 3 else env_dir
    files_dir = project_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    target = files_dir / safe_upload_filename(filename, default_name)
    if str(encoding or "base64").lower() in ("base64", "b64"):
        try:
            raw = base64.b64decode(str(content), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise SystemExit(f"Invalid base64 upload content for {target.name}: {exc}") from exc
        target.write_bytes(raw)
    else:
        target.write_text(str(content), encoding="utf-8")
    target.chmod(0o600)
    return target


def copy_repo_file_from_path(src, filename, default_name):
    project_dir = env_dir.parents[2] if len(env_dir.parents) >= 3 else env_dir
    files_dir = project_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    target = files_dir / safe_upload_filename(filename, default_name)
    shutil.copy2(str(src), target)
    target.chmod(0o600)
    return target


def stig_control_list(value):
    """Return STIG controls as a de-duplicated list of strings.

    Accepts a list or a string separated by commas, semicolons, or whitespace.
    """
    if isinstance(value, str):
        items = re.split(r"[\s,;]+", value)
    elif isinstance(value, (list, tuple)):
        items = []
        for entry in value:
            items.extend(re.split(r"[\s,;]+", str(entry)))
    else:
        items = []
    result = []
    for item in items:
        item = item.strip()
        if item and item not in result:
            result.append(item)
    return result


def merge_component(component, cfg):
    if not isinstance(cfg, dict):
        return

    # Playbooks historically load vault_dirsrv.yml / vars_dirsrv.yml
    # while the registry component key is "389ds".
    file_component = "dirsrv" if component in ("389ds", "dirsrv") else component
    vars_path = env_dir / f"vars_{file_component}.yml"
    vault_path = env_dir / f"vault_{file_component}.yml"

    vars_data = load_yaml(vars_path)
    vault_data = load_yaml(vault_path)
    vars_data_changed = False
    vault_data_changed = False

    public_values = {k: v for k, v in cfg.items() if not is_secret_key(k)}
    secret_values = {k: v for k, v in cfg.items() if is_secret_key(k)}
    passthrough_public_values = copy.deepcopy(public_values)

    quoted_public_keys = {
        "activation_key",
        "admin_activation_key",
        "admin_rhn_activation_key",
        "rhn_activation_key",
        "rhn_org_id",
        "org_id",
        "redhat_org_id",
        "satellite_install_rhn_activation_key",
        "satellite_install_rhn_org_id",
        "satellite_admin_rhn_activation_key",
        "satellite_rhn_org_id",
    }
    for quoted_key in quoted_public_keys:
        if quoted_key in public_values and public_values[quoted_key] is not None:
            public_values[quoted_key] = QuotedString(str(public_values[quoted_key]))

    if component == "satellite":
        satellite_role_only_keys = {
            "activation_key",
            "admin_activation_key",
            "admin_rhn_activation_key",
            "rhn_activation_key",
            "rhn_org_id",
            "org_id",
            "redhat_org_id",
            "satellite_install_rhn_activation_key",
            "satellite_install_rhn_org_id",
            "satellite_install_rhn_connected",
            "satellite_install_size",
            "satellite_install_size_profile",
            "satellite_install_min_memory_size",
            "satellite_install_min_cpu_count",
            "satellite_install_vg_name",
            "satellite_install_req_dirs",
            "satellite_install_data_device",
            "satellite_install_data_device_name",
            "satellite_install_data_disk_min_size",
            "satellite_config_manifest_file",
            "satellite_config_manifest_src",
            "satellite_config_manifest_path",
            "satellite_config_manifest_organization",
            "satellite_config_upload_manifest",
            "satellite_config_rhn_connected",
            "rhn_connected",
            "satellite_install_manifest_file",
            "satellite_install_manifest_path",
            "satellite_install_manifest_organization",
            "satellite_rhn_org_id",
            "satellite_manifest_file",
            "satellite_manifest_path",
            "satellite_manifest_organization",
            "manifest_file",
            "manifest_path",
            "manifest_filename",
            "manifest_organization",
            "manifest_encoding",
            "satellite_data_device",
            "satellite_data_device_name",
            "satellite_data_disk_min_size",
            "satellite_vg_name",
            "data_device",
            "data_device_name",
            "data_disk_min_size",
            "size",
            "req_dirs",
            "vg_name",
            "vgname",
            "oidc",
            "oidc_client_id",
            "oidc_realm",
            "oidc_keycloak_url",
            "oidc_issuer",
            "keycloak_url",
            "keycloak_admin_user",
            "capsule_hostname",
            "capsule_install_deployment_version",
            "capsule_install_location",
            "capsule_install_org_id",
            "capsule_install_activation_key",
            "capsule_install_satellite_fqdn",
            "capsule_install_min_memory_size",
            "capsule_install_min_cpu_count",
            "capsule_install_data_disk_min_size",
            "capsule_install_pulp_size",
            "capsule_install_pgsql_size",
            "capsule_install_data_device",
            "capsule_install_data_device_name",
            "capsule_install_vg_name",
            "capsule_install_req_dirs",
            "capsule_install_lifecycle_environments",
            "capsule_install_sync_wait_time",
            "capsule_install_setup_insights",
            "capsule_install_satellite_haproxy",
            "capsule_install_loadbalancer_fqdn",
            "capsule_install_loadbalancer_activation_key",
            "capsule_activation_key",
            "capsule_org_id",
            "capsule_location",
            "capsule_vg_name",
            "capsule_data_device",
            "capsule_data_device_name",
            "capsule_data_disk_min_size",
            "capsule_pulp_size",
            "capsule_pgsql_size",
            "loadbalancer_fqdn",
            "loadbalancer_activation_key",
            "satellite_haproxy",
            "lifecycle_environments",
        }
        satellite_stale_raw_keys = {
            "activation_key",
            "admin_activation_key",
            "admin_rhn_activation_key",
            "rhn_activation_key",
            "rhn_org_id",
            "org_id",
            "redhat_org_id",
            "satellite_install_rhn_activation_key",
            "satellite_install_rhn_org_id",
            "satellite_install_rhn_connected",
            "satellite_install_size",
            "satellite_install_size_profile",
            "satellite_install_min_memory_size",
            "satellite_install_min_cpu_count",
            "satellite_install_vg_name",
            "satellite_install_req_dirs",
            "satellite_install_data_device",
            "satellite_install_data_device_name",
            "satellite_install_data_disk_min_size",
            "satellite_config_manifest_file",
            "satellite_config_manifest_src",
            "satellite_config_manifest_path",
            "satellite_config_manifest_organization",
            "satellite_config_upload_manifest",
            "satellite_config_rhn_connected",
            "rhn_connected",
            "satellite_install_manifest_file",
            "satellite_install_manifest_path",
            "satellite_install_manifest_organization",
            "satellite_rhn_org_id",
            "satellite_manifest_file",
            "satellite_manifest_path",
            "satellite_manifest_organization",
            "manifest_file",
            "manifest_path",
            "manifest_filename",
            "manifest_organization",
            "manifest_encoding",
            "satellite_data_device",
            "satellite_data_device_name",
            "satellite_data_disk_min_size",
            "satellite_vg_name",
            "data_device",
            "data_device_name",
            "data_disk_min_size",
            "size",
            "req_dirs",
            "vg_name",
            "vgname",
            "oidc",
            "oidc_client_id",
            "oidc_realm",
            "oidc_keycloak_url",
            "oidc_issuer",
            "keycloak_url",
            "keycloak_admin_user",
            "capsule_hostname",
            "capsule_install_deployment_version",
            "capsule_install_location",
            "capsule_install_org_id",
            "capsule_install_activation_key",
            "capsule_install_satellite_fqdn",
            "capsule_install_min_memory_size",
            "capsule_install_min_cpu_count",
            "capsule_install_data_disk_min_size",
            "capsule_install_pulp_size",
            "capsule_install_pgsql_size",
            "capsule_install_data_device",
            "capsule_install_data_device_name",
            "capsule_install_vg_name",
            "capsule_install_req_dirs",
            "capsule_install_lifecycle_environments",
            "capsule_install_sync_wait_time",
            "capsule_install_setup_insights",
            "capsule_install_satellite_haproxy",
            "capsule_install_loadbalancer_fqdn",
            "capsule_install_loadbalancer_activation_key",
            "capsule_activation_key",
            "capsule_org_id",
            "capsule_location",
            "capsule_vg_name",
            "capsule_data_device",
            "capsule_data_device_name",
            "capsule_data_disk_min_size",
            "capsule_pulp_size",
            "capsule_pgsql_size",
            "loadbalancer_fqdn",
            "loadbalancer_activation_key",
            "satellite_haproxy",
            "lifecycle_environments",
        }
        # Keep generated Capsule defaults unless the option is off (stripped later).
        satellite_stale_raw_keys = {
            key
            for key in satellite_stale_raw_keys
            if not str(key).startswith("capsule")
        }
        for satellite_key in satellite_role_only_keys:
            passthrough_public_values.pop(satellite_key, None)
        for satellite_key in satellite_stale_raw_keys:
            vars_data.pop(satellite_key, None)
            vault_data.pop(satellite_key, None)
        existing_satellite_config = copy.deepcopy(
            vars_data.get("component_config", {}).get(component, {})
        )
        for satellite_key in satellite_stale_raw_keys:
            existing_satellite_config.pop(satellite_key, None)
        satellite_manifest_payload_keys = {
            "satellite_manifest_content",
            "satellite_manifest_content_base64",
            "satellite_manifest_b64",
            "manifest_content",
            "manifest_content_base64",
            "manifest_b64",
        }
    elif component == "aap":
        aap_role_only_keys = {
            "deployment_version",
            "version",
            "namespace",
            "create_namespace",
            "operator_channel",
            "operator_approval",
            "operator_scope",
            "instance_name",
            "component_deployment",
            "minimal_footprint",
            "admin_username",
            "install_controller",
            "install_hub",
            "install_eda",
            "install_lightspeed",
            "controller_replicas",
            "controller_projects_persistence",
            "controller_projects_storage_size",
            "eda_replicas",
            "hub_storage_type",
            "hub_storage_override",
            "hub_storage_class",
            "hub_storage_size",
            "hub_s3_secret",
            "hub_azure_secret",
            "storage",
            "database_type",
            "postgres_storage",
            "postgres_storage_class",
            "postgres_storage_size",
            "database_secret",
            "postgres_requests_cpu",
            "postgres_requests_memory",
            "postgres_limits_cpu",
            "postgres_limits_memory",
            "platform_manifest_overrides",
            "controller_manifest_overrides",
            "hub_manifest_overrides",
            "eda_manifest_overrides",
            "license_mode",
            "subscription_manifest_file",
            "subscription_manifest_content_base64",
            "subscription_manifest_encoding",
            "rhn_username",
            "rhn_password",
            "rhn_subscription_id",
            "rhn_client_id",
            "rhn_client_secret",
            "install_target",
            "standalone_hostname",
            "standalone_database_hostname",
            "aap_setup_containerized",
            "aap_setup_down_type",
            "aap_setup_bundle_dir",
            "aap_setup_bundle_file",
            "aap_setup_ssh_user",
            "aap_gateway_cert_path",
            "aap_gateway_key_path",
            "aap_setup_custom_ca_path",
            "aap_setup_ssh_private_key",
        }
        for aap_key in aap_role_only_keys:
            passthrough_public_values.pop(aap_key, None)
            vars_data.pop(aap_key, None)
        existing_satellite_config = {}
    elif component == "rhbk":
        for rhbk_key in (
            "standalone_zip_upload_path",
            "standalone_zip_content_base64",
            # Preflight UI bookkeeping for removed Keycloak clients; not bootstrap input.
            "clients_dismissed",
        ):
            passthrough_public_values.pop(rhbk_key, None)
            vars_data.pop(rhbk_key, None)
        _rhbk_opts = [
            str(x).strip().lower()
            for x in ((preflight.get("component_options") or {}).get("rhbk") or [])
        ]
        if "standalone" not in _rhbk_opts:
            pop_all_standalone_keys(passthrough_public_values)
            pop_all_standalone_keys(vars_data)
        existing_satellite_config = {}
    elif component == "grafana":
        vars_data.setdefault("components_env", {}).setdefault("grafana", {})
        # Authoritative selection list for orchestrator / JT gates:
        # - explicit nonempty → those options
        # - explicit [] → no operations (never invent install)
        # - missing grafana key (legacy) → ["install"]
        _opts_root = preflight.get("component_options")
        if not isinstance(_opts_root, dict) or "grafana" not in _opts_root:
            grafana_opts_lower = []
            _grafana_selected_options = ["install"]
        else:
            grafana_options = _opts_root.get("grafana")
            if not isinstance(grafana_options, list):
                grafana_opts_lower = []
                _grafana_selected_options = ["install"]
            else:
                grafana_opts_lower = [
                    str(x).strip().lower()
                    for x in grafana_options
                    if str(x).strip()
                ]
                _grafana_selected_options = list(dict.fromkeys(grafana_opts_lower))
        vars_data["grafana_selected_options"] = _grafana_selected_options
        vars_data["components_env"]["grafana"]["grafana_selected_options"] = (
            _grafana_selected_options
        )
        vars_data_changed = True
        if "standalone" not in grafana_opts_lower:
            pop_all_standalone_keys(passthrough_public_values)
            pop_all_standalone_keys(vars_data)
        existing_satellite_config = {}
    elif component == "gitlab":
        _gitlab_opts = [
            str(x).strip().lower()
            for x in ((preflight.get("component_options") or {}).get("gitlab") or [])
        ]
        if "standalone" not in _gitlab_opts:
            pop_all_standalone_keys(passthrough_public_values)
            pop_all_standalone_keys(vars_data)
        existing_satellite_config = {}
    elif component == "ec2_ami_copy":
        for ec2_key in (
            "source_region",
            "dest_region",
            "source_image_id",
            "name",
            "description",
            "kms_key_id",
            "wait",
            "wait_timeout",
            "encrypted",
            "copy_image_tags",
            "tag_equality",
            "tags",
        ):
            passthrough_public_values.pop(ec2_key, None)
        existing_satellite_config = {}
    elif component == "ec2_instance":
        for ec2_key in (
            "name",
            "image_id",
            "instance_type",
            "subnet_id",
            "key_name",
            "security_group",
            "security_groups",
            "tags",
            "assign_public_ip",
            "volumes",
            "region",
            "wait",
            "wait_timeout",
            "instance_ids",
            "state",
            "filters",
            "include_attributes",
        ):
            passthrough_public_values.pop(ec2_key, None)
        existing_satellite_config = {}
    elif component == "s3_bucket_policy":
        for s3_key in (
            "name",
            "region",
            "aws_account_id",
            "reader_role_name",
            "policy_file",
            "endpoint_url",
        ):
            passthrough_public_values.pop(s3_key, None)
        existing_satellite_config = {}
    elif component == "aws":
        for aws_key in (
            "profile",
            "default_region",
            "access_key_id",
            "secret_access_key",
            "session_token",
            "awspca_access_key_id",
            "awspca_secret_access_key",
        ):
            passthrough_public_values.pop(aws_key, None)
        existing_satellite_config = {}
    else:
        existing_satellite_config = {}

    if public_values:
        vars_data.setdefault("component_config", {})
        existing_component_config = (
            existing_satellite_config
            if component == "satellite"
            else copy.deepcopy(vars_data["component_config"].get(component, {}))
        )
        # Empty storage from the UI must not clobber a real StorageClass
        # already present in group_vars / components_env (Zabbix PG PVCs).
        if not str(passthrough_public_values.get("storage") or "").strip():
            passthrough_public_values.pop("storage", None)
        vars_data["component_config"][component] = {
            **existing_component_config,
            **copy.deepcopy(
                public_values
                if component
                in ("aws", "ec2_ami_copy", "ec2_instance", "s3_bucket_policy")
                else passthrough_public_values
            ),
        }
        # Drop empty storage left in component_config from prior overlays.
        cfg_storage = vars_data["component_config"][component].get("storage")
        if cfg_storage is not None and not str(cfg_storage).strip():
            vars_data["component_config"][component].pop("storage", None)

        for k, v in passthrough_public_values.items():
            vars_data[k] = copy.deepcopy(v)

        if component == "pega":
            for field in (
                "namespace", "release_name", "chart_path", "values_file",
                "database_mode", "database_chart_path", "database_values_file",
                "opensearch_chart_path", "opensearch_values_file",
                "backingservices_chart_path", "backingservices_values_file",
                "helm_binary", "timeout",
            ):
                if field in public_values:
                    vars_data["ocp_pega_" + field] = public_values[field]
            registries = public_values.get("allowed_registries", [])
            if isinstance(registries, str):
                registries = [value.strip() for value in registries.split(",") if value.strip()]
            vars_data["ocp_pega_allowed_registries"] = registries

        if component == "grafana":
            vars_data.setdefault("components_env", {}).setdefault("grafana", {})
            if public_values.get("storage"):
                if apply_storage_var(
                    vars_data,
                    "grafana",
                    preflight,
                    public_values["storage"],
                    vars_data_changed,
                ):
                    vars_data_changed = True
            if public_values.get("folder_name"):
                vars_data["components_env"]["grafana"]["grafana_folder"] = (
                    public_values["folder_name"]
                )
            if public_values.get("hostname"):
                vars_data["components_env"]["grafana"]["hostname"] = public_values["hostname"]
            try:
                grafana_replicas = int(public_values.get("replicas"))
            except (TypeError, ValueError):
                grafana_replicas = None
            if grafana_replicas is not None and grafana_replicas > 0:
                vars_data["grafana_replicas"] = grafana_replicas
                vars_data["grafana_install_replicas"] = grafana_replicas
                vars_data["components_env"]["grafana"]["replicas"] = grafana_replicas
            folders = public_values.get("folders")
            if isinstance(folders, list):
                cleaned_folders = []
                for folder_item in folders:
                    if not isinstance(folder_item, dict):
                        cleaned_folders.append(folder_item)
                        continue
                    folder_copy = copy.deepcopy(folder_item)
                    folder_copy.pop("dashboards_path_manual", None)
                    cleaned_folders.append(folder_copy)
                named_folders = [
                    str(item.get("name") or "").strip()
                    for item in cleaned_folders
                    if isinstance(item, dict) and str(item.get("name") or "").strip()
                ]

                def pick_grafana_folder(wanted_names):
                    by_lower = {name.lower(): name for name in named_folders}
                    for wanted in wanted_names:
                        match = by_lower.get(str(wanted).lower())
                        if match:
                            return match
                    return named_folders[0] if named_folders else ""

                include_builtin = as_bool(
                    public_values.get("include_builtin_dashboards", True),
                    True,
                )
                selected_builtin = public_values.get("builtin_dashboards")
                if isinstance(selected_builtin, list):
                    selected_ids = {str(item) for item in selected_builtin}
                    chosen_builtin = [
                        item for item in GRAFANA_BUILTIN_DASHBOARDS
                        if item["id"] in selected_ids
                    ]
                elif include_builtin:
                    chosen_builtin = list(GRAFANA_BUILTIN_DASHBOARDS)
                else:
                    chosen_builtin = []
                # Lab boards ship under dashboards/<folder>. A partial checkbox
                # list limits that directory. The full set uploads every file there.
                # RHACS has no portable file; the CVE Analyzer job publishes it.
                selection_is_explicit = isinstance(selected_builtin, list)
                if selection_is_explicit or not include_builtin:
                    for folder in cleaned_folders:
                        if not isinstance(folder, dict):
                            continue
                        folder_name = str(folder.get("name") or "").strip()
                        folder_path = str(folder.get("dashboards_path") or "").strip()
                        if folder_path != f"dashboards/{folder_name}":
                            continue
                        catalog_files = [
                            item["file"]
                            for item in GRAFANA_BUILTIN_DASHBOARDS
                            if item.get("file")
                            and folder_name.lower() in [n.lower() for n in item["folder_names"]]
                        ]
                        if not catalog_files:
                            continue
                        folder["include_files"] = [
                            item["file"]
                            for item in chosen_builtin
                            if item.get("file")
                            and folder_name.lower() in [n.lower() for n in item["folder_names"]]
                        ]
                include_builtin = bool(chosen_builtin)
                extra_dashboards = public_values.get("extra_dashboards") or []
                if isinstance(extra_dashboards, list):
                    for extra in extra_dashboards:
                        if not isinstance(extra, dict):
                            continue
                        source = str(extra.get("source") or "").strip()
                        dashboards_path = str(extra.get("dashboards_path") or "").strip()
                        source_type = str(extra.get("source_type") or "path").strip() or "path"
                        if source_type == "git":
                            if not source:
                                continue
                        elif not dashboards_path:
                            continue
                        requested = str(extra.get("folder") or "").strip()
                        target = (
                            requested
                            if requested in named_folders
                            else pick_grafana_folder([])
                        )
                        cleaned_folders.append(
                            {
                                "name": target,
                                "source_type": source_type,
                                "source": source or ".",
                                "dashboards_path": dashboards_path,
                                "datasource_mode": "none",
                            }
                        )
                vars_data["grafana_include_builtin_dashboards"] = bool(include_builtin)
                vars_data["components_env"]["grafana"]["grafana_include_builtin_dashboards"] = bool(
                    include_builtin
                )
                vars_data["grafana_folders"] = cleaned_folders
                vars_data["components_env"]["grafana"]["grafana_folders"] = copy.deepcopy(
                    cleaned_folders)
            datasources = public_values.get("datasources")
            if isinstance(datasources, list):
                normalized_ds = []
                for idx, ds_item in enumerate(datasources):
                    if not isinstance(ds_item, dict):
                        continue
                    ds_copy = copy.deepcopy(ds_item)
                    bearer = ds_copy.pop("bearer_token", None)
                    if not bearer:
                        secret_ds = secret_values.get("datasources")
                        if (
                            isinstance(secret_ds, list)
                            and idx < len(secret_ds)
                            and isinstance(secret_ds[idx], dict)
                        ):
                            bearer = secret_ds[idx].get("bearer_token")
                    if bearer:
                        vault_key = f"vault_grafana_ds_{idx}_bearer_token"
                        vault_data[vault_key] = QuotedString(str(bearer))
                        ds_copy["bearer_token"] = vault_ref(vault_key)
                        vault_data_changed = True
                    normalized_ds.append(ds_copy)
                vars_data["grafana_datasources"] = copy.deepcopy(normalized_ds)
                vars_data["components_env"]["grafana"]["grafana_datasources"] = (
                    copy.deepcopy(normalized_ds)
                )
            datasource_sources = public_values.get("datasource_sources")
            if isinstance(datasource_sources, list):
                vars_data["grafana_datasource_sources"] = copy.deepcopy(
                    datasource_sources
                )
                vars_data["components_env"]["grafana"][
                    "grafana_datasource_sources"
                ] = copy.deepcopy(datasource_sources)
            email = public_values.get("email") or public_values.get("grafana_email")
            if isinstance(email, dict):
                normalized_email = {
                    "enabled": email.get("enabled"),
                    "host": first_present(email.get("host"), email.get("smtp_host")),
                    "port": first_present(email.get("port"), email.get("smtp_port"), 587),
                    "user": first_present(email.get("user"), email.get("smtp_user")),
                    "password": first_present(
                        email.get("password"), email.get("smtp_password")
                    ),
                    "from_address": email.get("from_address"),
                    "from_name": email.get("from_name", "Grafana"),
                }
                vars_data["grafana_email"] = copy.deepcopy(normalized_email)
                vars_data["components_env"]["grafana"]["grafana_email"] = copy.deepcopy(
                    normalized_email
                )
            oidc = public_values.get("oidc")
            grafana_issuer_manual = False
            if isinstance(oidc, dict):
                oidc = copy.deepcopy(oidc)
                grafana_issuer_manual = (
                    bool(oidc.pop("issuer_manual", False))
                    and preflight_oidc.grafana_oidc_issuer_has_realm(oidc.get("issuer"))
                )
                oidc.pop("issuer_derived", None)
                oidc.pop("keycloak_mode", None)
                oidc.pop("admin_password", None)
                oidc.pop("discovery_fingerprint", None)
                oidc.pop("discovery_summary", None)
                vars_data["oidc"] = oidc
                vars_data["components_env"]["grafana"]["oidc"] = copy.deepcopy(oidc)
            alert_folders = public_values.get("alert_folders")
            if isinstance(alert_folders, list):
                cleaned_alert_folders = []
                for alert_item in alert_folders:
                    if not isinstance(alert_item, dict):
                        continue
                    alert_copy = copy.deepcopy(alert_item)
                    alert_copy.pop("alerts_path_manual", None)
                    alert_name = str(alert_copy.get("name") or "").strip()
                    alert_path = str(alert_copy.get("alerts_path") or "").strip()
                    if not alert_name and not alert_path:
                        continue
                    cleaned_alert_folders.append(alert_copy)
                vars_data["grafana_alert_folders"] = cleaned_alert_folders
                vars_data["components_env"]["grafana"]["grafana_alert_folders"] = (
                    copy.deepcopy(cleaned_alert_folders)
                )
            grafana_opts = (
                (preflight.get("component_options") or {}).get("grafana") or []
            )
            grafana_opts_lower = [str(x).strip().lower() for x in grafana_opts]
            grafana_standalone = "standalone" in grafana_opts_lower
            if (
                preflight_oidc.grafana_oidc_uses_saved_rhbk(preflight)
                and not grafana_standalone
                and "oidc" in grafana_opts_lower
            ):
                oidc_cfg = vars_data.get("oidc")
                if not isinstance(oidc_cfg, dict):
                    oidc_cfg = {}
                if preflight_oidc.grafana_oidc_is_explicitly_disabled(preflight):
                    oidc_cfg = {**oidc_cfg, "enabled": False}
                    vars_data["oidc"] = copy.deepcopy(oidc_cfg)
                    vars_data["components_env"]["grafana"]["oidc"] = copy.deepcopy(
                        oidc_cfg
                    )
                    vars_data_changed = True
                elif oidc_cfg.get("enabled") is not True:
                    oidc_cfg = {
                        **oidc_cfg,
                        "enabled": True,
                        "client_id": oidc_cfg.get("client_id") or "grafana-client",
                        "client_secret": oidc_cfg.get("client_secret") or "",
                        "scopes": oidc_cfg.get("scopes")
                        or ["openid", "profile", "email", "groups"],
                        "default_role": oidc_cfg.get("default_role") or "Viewer",
                        "role_map": oidc_cfg.get("role_map")
                        or [
                            {"group": "ocp-cluster-admin", "role": "GrafanaAdmin"},
                            {"group": "ocp-cluster-devel", "role": "Viewer"},
                            {"group": "ocp-cluster-ops", "role": "Editor"},
                            {"group": "ocp-cluster-readonly", "role": "Viewer"},
                        ],
                    }
                    issuer, _realm = rhbk_oidc_issuer_url(preflight, vars_data)
                    if issuer and not grafana_issuer_manual and not oidc_cfg.get("issuer"):
                        oidc_cfg["issuer"] = issuer
                    vars_data["oidc"] = copy.deepcopy(oidc_cfg)
                    vars_data["components_env"]["grafana"]["oidc"] = copy.deepcopy(
                        oidc_cfg
                    )
                    vars_data_changed = True
            if (
                preflight_oidc.grafana_oidc_uses_saved_rhbk(preflight)
                and not grafana_standalone
                and "oidc" in grafana_opts_lower
                and not grafana_issuer_manual
                and not preflight_oidc.grafana_oidc_is_explicitly_disabled(preflight)
            ):
                oidc_cfg = vars_data.get("oidc")
                if not isinstance(oidc_cfg, dict):
                    oidc_cfg = {}
                issuer, _realm = rhbk_oidc_issuer_url(preflight, vars_data)
                if issuer and oidc_cfg.get("issuer") != issuer:
                    oidc_cfg["issuer"] = issuer
                    vars_data["oidc"] = copy.deepcopy(oidc_cfg)
                    vars_data["components_env"]["grafana"]["oidc"] = copy.deepcopy(
                        oidc_cfg
                    )
                    vars_data_changed = True
            grafana_oidc_settings = preflight_oidc.resolve_grafana_oidc_settings(preflight)
            if (
                not grafana_standalone
                and "oidc" in grafana_opts_lower
                and not preflight_oidc.grafana_oidc_is_explicitly_disabled(preflight)
            ):
                oidc_cfg = vars_data.get("oidc")
                if not isinstance(oidc_cfg, dict):
                    oidc_cfg = {}
                if grafana_oidc_settings["hostname"]:
                    oidc_cfg["hostname"] = grafana_oidc_settings["hostname"]
                    oidc_cfg["keycloak_hostname"] = grafana_oidc_settings["hostname"]
                if grafana_oidc_settings["realm"]:
                    oidc_cfg["realm"] = grafana_oidc_settings["realm"]
                oidc_cfg["verify_ssl"] = grafana_oidc_settings["verify_ssl"]
                oidc_cfg["skip_tls_verify"] = grafana_oidc_settings["skip_tls"]
                if grafana_oidc_settings["ca_pem"]:
                    oidc_cfg["ca_pem"] = grafana_oidc_settings["ca_pem"]
                if (
                    grafana_oidc_settings["mode"] != "manual"
                    and grafana_oidc_settings["derived_issuer"]
                    and not grafana_issuer_manual
                ):
                    oidc_cfg["issuer"] = grafana_oidc_settings["derived_issuer"]
                vars_data["oidc"] = copy.deepcopy(oidc_cfg)
                vars_data["components_env"]["grafana"]["oidc"] = copy.deepcopy(oidc_cfg)
                vars_data_changed = True
            if "alerts_enabled" in public_values:
                vars_data["grafana_alerts_enabled"] = as_bool(
                    public_values.get("alerts_enabled"), False)
                vars_data["components_env"]["grafana"][
                    "grafana_alerts_enabled"
                ] = vars_data["grafana_alerts_enabled"]
            elif "alerts" in grafana_opts_lower:
                vars_data["grafana_alerts_enabled"] = True
                vars_data["components_env"]["grafana"]["grafana_alerts_enabled"] = True
            grafana_api_key = first_present(
                secret_values.get("api_key"),
                secret_values.get("grafana_api_key"),
            )
            if grafana_api_key:
                vars_data["grafana_api_key"] = vault_ref("vault_grafana_api_key")
                vault_data["vault_grafana_api_key"] = QuotedString(str(grafana_api_key))
                vault_data_changed = True
            if "group_cluster_dashboards" in public_values:
                vars_data["grafana_group_cluster_dashboards"] = as_bool(
                    public_values.get("group_cluster_dashboards"), True
                )
                vars_data["components_env"]["grafana"]["grafana_group_cluster_dashboards"] = (
                    vars_data["grafana_group_cluster_dashboards"]
                )
            # Database backend: sqlite (default) | postgres (+ provisioned or external).
            db_type = str(
                first_present(
                    public_values.get("database_type"),
                    public_values.get("grafana_database_type"),
                    (public_values.get("database") or {}).get("type")
                    if isinstance(public_values.get("database"), dict)
                    else None,
                    "sqlite",
                )
                or "sqlite"
            ).strip().lower()
            if db_type not in ("sqlite", "postgres"):
                db_type = "sqlite"
            vars_data["grafana_database_type"] = db_type
            vars_data["components_env"]["grafana"]["grafana_database_type"] = db_type
            db_cfg = public_values.get("database") if isinstance(
                public_values.get("database"), dict) else {}
            provision_raw = first_present(
                public_values.get("database_provision"),
                public_values.get("grafana_database_provision"),
                db_cfg.get("provision"),
                True,
            )
            provision = as_bool(provision_raw, True)
            # Explicit external host implies do not provision in-cluster.
            ext_host = first_present(
                public_values.get("postgres_host"),
                public_values.get("grafana_postgres_host"),
                db_cfg.get("host"),
            )
            if ext_host and str(ext_host).strip():
                provision = False
                vars_data["grafana_postgres_host"] = str(ext_host).strip()
                vars_data["components_env"]["grafana"]["grafana_postgres_host"] = (
                    vars_data["grafana_postgres_host"]
                )
            vars_data["grafana_database_provision"] = provision
            vars_data["components_env"]["grafana"]["grafana_database_provision"] = provision
            pg_storage = first_present(
                public_values.get("postgres_storage"),
                public_values.get("postgres_storage_class"),
                public_values.get("grafana_postgres_storage_class"),
                db_cfg.get("storage_class"),
            )
            if pg_storage:
                vars_data["grafana_postgres_storage_class"] = str(pg_storage)
                vars_data["components_env"]["grafana"][
                    "grafana_postgres_storage_class"
                ] = str(pg_storage)
            pg_size = first_present(
                public_values.get("postgres_storage_size"),
                public_values.get("grafana_postgres_storage_size"),
                db_cfg.get("storage_size"),
            )
            if pg_size:
                vars_data["grafana_postgres_storage_size"] = str(pg_size)
                vars_data["components_env"]["grafana"][
                    "grafana_postgres_storage_size"
                ] = str(pg_size)
            for src_key, dest_key in (
                ("postgres_image", "grafana_postgres_image"),
                ("postgres_database", "grafana_postgres_database"),
                ("postgres_user", "grafana_postgres_user"),
                ("postgres_ssl_mode", "grafana_postgres_ssl_mode"),
            ):
                val = first_present(
                    public_values.get(src_key),
                    public_values.get(dest_key),
                    db_cfg.get(src_key.replace("postgres_", "")),
                )
                if val is not None and str(val).strip() != "":
                    vars_data[dest_key] = str(val).strip()
                    vars_data["components_env"]["grafana"][dest_key] = str(val).strip()
            pg_password = first_present(
                secret_values.get("postgres_password"),
                secret_values.get("grafana_postgres_password"),
                (secret_values.get("database") or {}).get("password")
                if isinstance(secret_values.get("database"), dict)
                else None,
                public_values.get("postgres_password"),
            )
            if pg_password and str(pg_password).strip():
                vars_data["grafana_postgres_password"] = vault_ref(
                    "vault_grafana_postgres_password"
                )
                vault_data["vault_grafana_postgres_password"] = QuotedString(
                    str(pg_password)
                )
                vault_data_changed = True
            # OpenShift route hostname wins. Standalone VM hostname only when option selected.
            ocp_grafana_host = first_present(public_values.get("hostname"))
            if ocp_grafana_host:
                host_clean = re.sub(
                    r"^https?://", "", str(ocp_grafana_host)
                ).split("/")[0].strip()
                if host_clean:
                    vars_data["grafana_hostname"] = host_clean
                    vars_data["grafana_install_hostname"] = host_clean
                    vars_data["components_env"]["grafana"]["hostname"] = host_clean
                    vars_data["hostname"] = host_clean
            if grafana_standalone:
                standalone_hostname = first_present(public_values.get("standalone_hostname"))
                if standalone_hostname:
                    vars_data["install_grafana_hostname"] = str(standalone_hostname)
                    if not vars_data.get("grafana_hostname"):
                        vars_data["grafana_hostname"] = str(standalone_hostname)
                rpm_path = first_present(public_values.get("standalone_rpm_path"))
                if rpm_path:
                    vars_data["grafana_rpm_path"] = str(rpm_path)
                    vars_data["install_grafana_rpm_path"] = str(rpm_path)
                rpm_url = first_present(public_values.get("standalone_rpm_url"))
                if rpm_url:
                    vars_data["grafana_rpm_url"] = str(rpm_url)
                    vars_data["install_grafana_rpm_url"] = str(rpm_url)
            # Community catalog channel is "v5" — version strings like 5.20.0 never resolve.
            vars_data["operator_channel"] = "v5"
            vars_data["operator_name"] = "grafana-operator"
            vars_data["operator_source"] = "community-operators"
            vars_data["operator_source_namespace"] = "openshift-marketplace"
            vars_data["operator_csv_contains"] = "grafana-operator"
            vars_data["operator_name_substring"] = "grafana-operator"
            vars_data.setdefault("components_env", {}).setdefault("grafana", {})
            vars_data["components_env"]["grafana"]["operator_channel"] = "v5"
            vars_data.setdefault("component_config", {}).setdefault("grafana", {})
            vars_data["component_config"]["grafana"]["operator_channel"] = "v5"
            vars_data_changed = True
            if grafana_standalone:
                rhn_org = first_present(public_values.get("standalone_rhn_org_id"))
                if rhn_org:
                    vars_data["install_grafana_rhn_org_id"] = str(rhn_org)
                rhn_key = first_present(secret_values.get("standalone_rhn_activation_key"))
                if rhn_key:
                    vars_data["install_grafana_rhn_activation_key"] = vault_ref(
                        "vault_grafana_rhn_activation_key"
                    )
                    vault_data["vault_grafana_rhn_activation_key"] = QuotedString(str(rhn_key))
                    vault_data_changed = True
            # OCP Grafana admin (UI admin_password; standalone_admin_password only if standalone).
            grafana_admin_user = first_present(
                public_values.get("admin_user"),
                public_values.get("standalone_admin_user") if grafana_standalone else None,
                "admin",
            )
            if grafana_admin_user:
                vars_data["grafana_admin_user"] = str(grafana_admin_user)
                vars_data["grafana_install_admin_user"] = str(grafana_admin_user)
            grafana_admin_password = first_present(
                secret_values.get("admin_password"),
                secret_values.get("grafana_admin_password"),
                secret_values.get("standalone_admin_password") if grafana_standalone else None,
            )
            if grafana_admin_password:
                vars_data["grafana_admin_password"] = vault_ref(
                    "vault_grafana_admin_password"
                )
                vars_data["grafana_install_admin_password"] = vault_ref(
                    "vault_grafana_admin_password"
                )
                vault_data["vault_grafana_admin_password"] = QuotedString(
                    str(grafana_admin_password)
                )
                vault_data["grafana_admin_password"] = QuotedString(
                    str(grafana_admin_password)
                )
                vault_data_changed = True
            elif not first_present(
                vars_data.get("grafana_admin_password"),
                vault_data.get("vault_grafana_admin_password"),
                vault_data.get("grafana_admin_password"),
            ):
                fail_missing_password(
                    "Grafana",
                    "component_config.grafana.admin_password"
                    + (" or standalone_admin_password" if grafana_standalone else ""),
                )
            if not grafana_standalone:
                purge_standalone_install_vars(vars_data, "grafana")
                vars_data_changed = True
            if route_grafana_nested_secrets(vars_data, vault_data):
                vars_data_changed = True
                vault_data_changed = True

        if component == "gitlab":
            gitlab_opts = (
                (preflight.get("component_options") or {}).get("gitlab") or []
            )
            gitlab_standalone = "standalone" in [
                str(x).strip().lower() for x in gitlab_opts
            ]
            ocp_gitlab_host = first_present(public_values.get("hostname"))
            if ocp_gitlab_host:
                host_clean = strip_host(ocp_gitlab_host)
                if host_clean:
                    vars_data["gitlab_hostname"] = host_clean
                    vars_data["gitlab_install_hostname"] = host_clean
                    vars_data["hostname"] = host_clean
                    vars_data.setdefault("components_env", {}).setdefault("gitlab", {})
                    vars_data["components_env"]["gitlab"]["hostname"] = host_clean
                    vars_data_changed = True
            if public_values.get("storage"):
                if apply_storage_var(
                    vars_data,
                    "gitlab",
                    preflight,
                    public_values["storage"],
                    vars_data_changed,
                ):
                    vars_data_changed = True
            storage_size = first_present(
                public_values.get("storage_size"),
                public_values.get("gitlab_storage_size"),
            )
            if storage_size:
                vars_data["gitlab_install_storage_size"] = str(storage_size)
                vars_data_changed = True
            chart_requested = str(public_values.get("chart_version") or "").strip()
            if not chart_requested or chart_requested.lower() in ("auto", "detect", "latest"):
                chart_requested = "auto"
            vars_data["chart_version"] = chart_requested
            vars_data["gitlab_install_chart_version"] = chart_requested
            vars_data.setdefault("components_env", {}).setdefault("gitlab", {})
            vars_data["components_env"]["gitlab"]["chart_version"] = chart_requested
            vars_data_changed = True
            standalone_hostname = first_present(public_values.get("standalone_hostname"))
            if gitlab_standalone and standalone_hostname:
                vars_data["gitlab_hostname"] = str(standalone_hostname)
                vars_data["install_gitlab_hostname"] = str(standalone_hostname)
            external_url = (
                first_present(public_values.get("standalone_external_url"))
                if gitlab_standalone
                else None
            )
            if external_url:
                vars_data["gitlab_external_url"] = str(external_url)
                vars_data["install_gitlab_external_url"] = str(external_url)
            edition = (
                first_present(public_values.get("standalone_edition"))
                if gitlab_standalone
                else None
            )
            if edition:
                vars_data["gitlab_edition"] = str(edition)
                vars_data["install_gitlab_edition"] = str(edition)
            rpm_path = first_present(public_values.get(
                "standalone_rpm_path")) if gitlab_standalone else None
            if rpm_path:
                vars_data["gitlab_rpm_path"] = str(rpm_path)
                vars_data["install_gitlab_rpm_path"] = str(rpm_path)
            rpm_url = first_present(public_values.get("standalone_rpm_url")
                                    ) if gitlab_standalone else None
            if rpm_url:
                vars_data["gitlab_rpm_url"] = str(rpm_url)
                vars_data["install_gitlab_rpm_url"] = str(rpm_url)
            if gitlab_standalone and secret_values.get("standalone_root_password"):
                vars_data["gitlab_root_password"] = vault_ref("vault_gitlab_root_password")
                vars_data["gitlab_install_root_password"] = vault_ref(
                    "vault_gitlab_root_password"
                )
                vars_data["root_password"] = vault_ref("vault_gitlab_root_password")
                vault_data["vault_gitlab_root_password"] = QuotedString(
                    str(secret_values.get("standalone_root_password"))
                )
                vault_data["gitlab_root_password"] = QuotedString(
                    str(secret_values.get("standalone_root_password"))
                )
                vault_data_changed = True
            elif not gitlab_standalone:
                gitlab_operator_only = as_bool(public_values.get("operator_only"), False)
                ocp_root_password = first_present(
                    secret_values.get("root_password"),
                    secret_values.get("gitlab_root_password"),
                    secret_values.get("gitlab_install_root_password"),
                )
                if ocp_root_password and str(ocp_root_password).strip():
                    vars_data["gitlab_root_password"] = vault_ref(
                        "vault_gitlab_root_password"
                    )
                    vars_data["gitlab_install_root_password"] = vault_ref(
                        "vault_gitlab_root_password"
                    )
                    vars_data["root_password"] = vault_ref("vault_gitlab_root_password")
                    vault_data["vault_gitlab_root_password"] = QuotedString(
                        str(ocp_root_password)
                    )
                    vault_data["gitlab_root_password"] = QuotedString(
                        str(ocp_root_password)
                    )
                    vault_data_changed = True
                elif not gitlab_operator_only and not first_present(
                    vars_data.get("gitlab_install_root_password"),
                    vars_data.get("gitlab_root_password"),
                    vault_data.get("vault_gitlab_root_password"),
                    vault_data.get("gitlab_root_password"),
                ):
                    fail_missing_password(
                        "GitLab",
                        "component_config.gitlab.root_password",
                    )
            tls_crt = (
                first_present(
                    secret_values.get("standalone_tls_crt"),
                    public_values.get("standalone_tls_crt"),
                )
                if gitlab_standalone
                else None
            )
            tls_key = (
                first_present(secret_values.get("standalone_tls_key"))
                if gitlab_standalone
                else None
            )
            if tls_crt:
                vars_data["gitlab_tls_crt"] = vault_ref("vault_gitlab_tls_crt")
                vault_data["vault_gitlab_tls_crt"] = QuotedString(str(tls_crt))
                vault_data["gitlab_tls_crt"] = QuotedString(str(tls_crt))
                vault_data_changed = True
            if tls_key:
                vars_data["gitlab_tls_key"] = vault_ref("vault_gitlab_tls_key")
                vault_data["vault_gitlab_tls_key"] = QuotedString(str(tls_key))
                vault_data["gitlab_tls_key"] = QuotedString(str(tls_key))
                vault_data_changed = True
            rhn_org = first_present(public_values.get(
                "standalone_rhn_org_id")) if gitlab_standalone else None
            if rhn_org:
                vars_data["install_gitlab_rhn_org_id"] = str(rhn_org)
                vars_data["gitlab_rhn_org_id"] = str(rhn_org)
            rhn_key = (
                first_present(secret_values.get("standalone_rhn_activation_key"))
                if gitlab_standalone
                else None
            )
            if rhn_key:
                vars_data["install_gitlab_rhn_activation_key"] = vault_ref(
                    "vault_gitlab_rhn_activation_key"
                )
                vault_data["vault_gitlab_rhn_activation_key"] = QuotedString(str(rhn_key))
                vault_data_changed = True

            if not gitlab_standalone:
                vars_data.setdefault("components_env", {}).setdefault("gitlab", {})
                provision_raw = first_present(
                    public_values.get("database_provision"),
                    public_values.get("gitlab_database_provision"),
                    True,
                )
                provision = as_bool(provision_raw, True)
                ext_host = first_present(
                    public_values.get("postgres_host"),
                    public_values.get("gitlab_postgres_host"),
                )
                if ext_host and str(ext_host).strip():
                    provision = False
                    vars_data["gitlab_install_postgres_host"] = str(ext_host).strip()
                    vars_data["components_env"]["gitlab"][
                        "gitlab_install_postgres_host"
                    ] = vars_data["gitlab_install_postgres_host"]
                vars_data["gitlab_install_database_provision"] = provision
                vars_data["components_env"]["gitlab"][
                    "gitlab_install_database_provision"
                ] = provision
                pg_storage = first_present(
                    public_values.get("postgres_storage"),
                    public_values.get("postgres_storage_class"),
                    public_values.get("gitlab_postgres_storage_class"),
                )
                if pg_storage:
                    vars_data["gitlab_install_postgres_storage_class"] = str(pg_storage)
                    vars_data["components_env"]["gitlab"][
                        "gitlab_install_postgres_storage_class"
                    ] = str(pg_storage)
                pg_size = first_present(
                    public_values.get("postgres_storage_size"),
                    public_values.get("gitlab_postgres_storage_size"),
                )
                if pg_size:
                    vars_data["gitlab_install_postgres_storage_size"] = str(pg_size)
                    vars_data["components_env"]["gitlab"][
                        "gitlab_install_postgres_storage_size"
                    ] = str(pg_size)
                pg_image = first_present(
                    public_values.get("postgres_image"),
                    public_values.get("gitlab_postgres_image"),
                )
                if pg_image:
                    vars_data["gitlab_install_postgres_image"] = str(pg_image)
                    vars_data["components_env"]["gitlab"][
                        "gitlab_install_postgres_image"
                    ] = str(pg_image)
                pg_password = first_present(
                    secret_values.get("postgres_password"),
                    secret_values.get("gitlab_postgres_password"),
                    public_values.get("postgres_password"),
                )
                if pg_password and str(pg_password).strip():
                    vars_data["gitlab_install_postgres_password"] = vault_ref(
                        "vault_gitlab_postgres_password"
                    )
                    vault_data["vault_gitlab_postgres_password"] = QuotedString(
                        str(pg_password)
                    )
                    vault_data_changed = True
                gitlab_plain = {
                    "tls_mode": "gitlab_install_tls_mode",
                    "tls_secret_name": "gitlab_install_tls_secret_name",
                    "tls_issuer_name": "gitlab_install_tls_issuer_name",
                    "tls_issuer_kind": "gitlab_install_tls_issuer_kind",
                    "object_storage_region": "gitlab_install_object_storage_region",
                    "redis_host": "gitlab_install_redis_host",
                    "redis_image": "gitlab_install_redis_image",
                    "redis_storage_size": "gitlab_install_redis_storage_size",
                    "redis_storage_class": "gitlab_install_redis_storage_class",
                    "postgres_image": "gitlab_install_postgres_image",
                    "bucket_job_image": "gitlab_install_bucket_job_image",
                }
                for public_key, var_name in gitlab_plain.items():
                    value = first_present(public_values.get(public_key))
                    if value is not None and str(value).strip():
                        vars_data[var_name] = str(value).strip()
                        vars_data["components_env"]["gitlab"][var_name] = vars_data[var_name]
                        vars_data_changed = True
                if public_values.get("replicas") not in (None, ""):
                    vars_data["gitlab_install_replicas"] = int(public_values.get("replicas"))
                    vars_data_changed = True
                # GitLab only consumes existing S3 storage. Drop settings from the
                # retired GitLab-owned object storage deployment.
                gitlab_env = vars_data["components_env"]["gitlab"]
                gitlab_cfg = (vars_data.get("component_config") or {}).get("gitlab") or {}
                operator_version = str(public_values.get("operator_version") or "").strip()
                if operator_version.lower() in ("", "auto", "latest"):
                    operator_version = "latest"
                gitlab_operator_vars = {
                    "gitlab_install_operator_requested_version": operator_version,
                    "gitlab_install_operator_catalog": str(
                        public_values.get("operator_catalog_source") or ""
                    ).strip(),
                    "gitlab_install_operator_channel": str(
                        public_values.get("operator_catalog_channel") or ""
                    ).strip(),
                    "gitlab_install_operator_only": gitlab_operator_only,
                }
                for var_name, value in gitlab_operator_vars.items():
                    vars_data[var_name] = value
                    gitlab_env[var_name] = value
                for retired in ("mode", "image", "storage_size", "storage_class", "port", "tls"):
                    for target in (vars_data, gitlab_env, gitlab_cfg):
                        target.pop(f"object_storage_{retired}", None)
                        target.pop(f"gitlab_install_object_storage_{retired}", None)
                legacy_mode = str(public_values.get("object_storage_mode") or "").strip().lower()
                # Saved configs that chose the retired dedicated mode can only
                # continue with the storage their installed GitLab already uses.
                s3_keep = as_bool(
                    public_values.get("object_storage_keep_existing"), legacy_mode == "dedicated"
                )
                s3_endpoint = str(public_values.get("object_storage_endpoint") or "").strip()
                if s3_keep:
                    # An installed GitLab keeps its current connection at runtime.
                    s3_endpoint = ""
                elif s3_endpoint and (legacy_mode == "external" or "://" not in s3_endpoint):
                    s3_host = re.sub(r"^https?://", "", s3_endpoint).rstrip("/")
                    if not re.search(r":[0-9]+$", s3_host):
                        s3_host += f":{int(public_values.get('object_storage_port') or 9000)}"
                    s3_tls = as_bool(public_values.get("object_storage_tls"), False)
                    s3_endpoint = ("https://" if s3_tls else "http://") + s3_host
                s3_buckets = public_values.get("object_storage_buckets") or {}
                s3_vars = {
                    "endpoint": s3_endpoint,
                    "tls_verify": as_bool(public_values.get("object_storage_tls_verify"), True),
                    "ca_cert": str(public_values.get("object_storage_ca_cert") or "").strip(),
                    "path_style": as_bool(public_values.get("object_storage_path_style"), True),
                    "buckets": {
                        str(key): str(value).strip()
                        for key, value in (
                            s3_buckets.items() if isinstance(s3_buckets, dict) else []
                        )
                        if value and str(value).strip()
                    },
                    "keep_existing": s3_keep,
                    "replacement": str(public_values.get("object_storage_replacement") or "").strip().lower(),
                }
                for s3_key, s3_value in s3_vars.items():
                    vars_data[f"gitlab_install_object_storage_{s3_key}"] = s3_value
                    gitlab_env[f"gitlab_install_object_storage_{s3_key}"] = s3_value
                # Always written, so turning the override off also clears an earlier opt-in.
                allow_nfs = as_bool(public_values.get("allow_unsupported_nfs"), False)
                vars_data["gitlab_install_allow_unsupported_nfs"] = allow_nfs
                gitlab_env["gitlab_install_allow_unsupported_nfs"] = allow_nfs
                vars_data["gitlab_install_redis_provision"] = as_bool(
                    public_values.get("redis_provision"), True
                )
                vars_data["gitlab_install_object_storage_create_buckets"] = as_bool(
                    public_values.get("object_storage_create_buckets"), False
                )
                # Pod recovery and database reset are retired from GitLab installation.
                for retired in ("recover_stuck_pods", "postgres_reset_data"):
                    for target in (vars_data, gitlab_env, gitlab_cfg):
                        target.pop(retired, None)
                        target.pop(f"gitlab_install_{retired}", None)
                connectivity = str(
                    preflight.get("connectivity")
                    or preflight.get("deployment_mode")
                    or ""
                ).strip().lower()
                vars_data["gitlab_install_disconnected"] = connectivity in {
                    "disconnected",
                    "air-gapped",
                    "airgapped",
                }
                vars_data_changed = True
                object_access = first_present(
                    secret_values.get("object_storage_access_key"),
                    public_values.get("object_storage_access_key"),
                )
                object_secret = secret_values.get("object_storage_secret_key")
                if s3_keep:
                    object_access = object_secret = None
                    vars_data.pop("gitlab_install_object_storage_access_key", None)
                    vars_data.pop("gitlab_install_object_storage_secret_key", None)
                if object_access:
                    vars_data["gitlab_install_object_storage_access_key"] = vault_ref(
                        "vault_gitlab_object_storage_access_key"
                    )
                    vault_data["vault_gitlab_object_storage_access_key"] = QuotedString(
                        str(object_access)
                    )
                    vault_data_changed = True
                if object_secret:
                    vars_data["gitlab_install_object_storage_secret_key"] = vault_ref(
                        "vault_gitlab_object_storage_secret_key"
                    )
                    vault_data["vault_gitlab_object_storage_secret_key"] = QuotedString(
                        str(object_secret)
                    )
                    vault_data_changed = True
                redis_password = first_present(secret_values.get("redis_password"))
                if redis_password:
                    vars_data["gitlab_install_redis_password"] = vault_ref(
                        "vault_gitlab_redis_password"
                    )
                    vault_data["vault_gitlab_redis_password"] = QuotedString(str(redis_password))
                    vault_data_changed = True
                tls_crt = first_present(secret_values.get("tls_crt"), public_values.get("tls_crt"))
                tls_key = first_present(secret_values.get("tls_key"))
                if tls_crt:
                    vars_data["gitlab_install_tls_crt"] = vault_ref("vault_gitlab_tls_crt")
                    vault_data["vault_gitlab_tls_crt"] = QuotedString(str(tls_crt))
                    vault_data_changed = True
                if tls_key:
                    vars_data["gitlab_install_tls_key"] = vault_ref("vault_gitlab_tls_key")
                    vault_data["vault_gitlab_tls_key"] = QuotedString(str(tls_key))
                    vault_data_changed = True
                purge_standalone_install_vars(vars_data, "gitlab")
                vars_data_changed = True

        if component == "zabbix":
            ocp_host = first_present(public_values.get("hostname"))
            if ocp_host:
                host_clean = re.sub(
                    r"^https?://", "", str(ocp_host)
                ).split("/")[0].strip()
                if host_clean:
                    vars_data["zabbix_hostname"] = host_clean
                    vars_data["hostname"] = host_clean
                    vars_data.setdefault("components_env", {}).setdefault("zabbix", {})
                    vars_data["components_env"]["zabbix"]["hostname"] = host_clean
                    vars_data_changed = True
            if public_values.get("storage"):
                if apply_storage_var(
                    vars_data,
                    "zabbix",
                    preflight,
                    public_values["storage"],
                    vars_data_changed,
                ):
                    vars_data_changed = True
            vars_data.setdefault("components_env", {}).setdefault("zabbix", {})
            db_type = str(
                first_present(
                    public_values.get("database_type"),
                    public_values.get("zabbix_database_type"),
                    "postgres",
                )
                or "postgres"
            ).strip().lower()
            if db_type in ("mysql", "mariadb"):
                db_type = "mysql"
            else:
                db_type = "postgres"
            vars_data["zabbix_database_type"] = db_type
            vars_data["components_env"]["zabbix"]["zabbix_database_type"] = db_type
            provision_raw = first_present(
                public_values.get("database_provision"),
                public_values.get("zabbix_database_provision"),
                True,
            )
            provision = as_bool(provision_raw, True)
            ext_host = first_present(
                public_values.get("postgres_host"),
                public_values.get("zabbix_postgres_host"),
            )
            if ext_host and str(ext_host).strip():
                provision = False
                vars_data["zabbix_postgres_host"] = str(ext_host).strip()
                vars_data["components_env"]["zabbix"]["zabbix_postgres_host"] = (
                    vars_data["zabbix_postgres_host"]
                )
            vars_data["zabbix_database_provision"] = provision
            vars_data["components_env"]["zabbix"]["zabbix_database_provision"] = provision
            pg_storage = first_present(
                public_values.get("postgres_storage"),
                public_values.get("postgres_storage_class"),
                public_values.get("zabbix_postgres_storage_class"),
                public_values.get("storage"),
                (vars_data.get("components_env") or {}).get("zabbix", {}).get(
                    "storage"
                ),
                vars_data.get("storage"),
            )
            if pg_storage and str(pg_storage).strip():
                vars_data["zabbix_postgres_storage_class"] = str(pg_storage).strip()
                vars_data["components_env"]["zabbix"][
                    "zabbix_postgres_storage_class"
                ] = str(pg_storage).strip()
                if apply_storage_var(
                    vars_data,
                    "zabbix",
                    preflight,
                    str(pg_storage).strip(),
                    vars_data_changed,
                ):
                    vars_data_changed = True
            pg_size = first_present(
                public_values.get("postgres_storage_size"),
                public_values.get("zabbix_postgres_storage_size"),
            )
            if pg_size:
                vars_data["zabbix_postgres_storage_size"] = str(pg_size)
                vars_data["components_env"]["zabbix"][
                    "zabbix_postgres_storage_size"
                ] = str(pg_size)
            pg_image = first_present(
                public_values.get("postgres_image"),
                public_values.get("zabbix_postgres_image"),
            )
            if pg_image:
                vars_data["zabbix_postgres_image"] = str(pg_image)
                vars_data["components_env"]["zabbix"]["zabbix_postgres_image"] = str(
                    pg_image
                )
            pg_password = first_present(
                secret_values.get("postgres_password"),
                secret_values.get("zabbix_postgres_password"),
                public_values.get("postgres_password"),
            )
            if pg_password and str(pg_password).strip():
                vars_data["zabbix_postgres_password"] = vault_ref(
                    "vault_zabbix_postgres_password"
                )
                vault_data["vault_zabbix_postgres_password"] = QuotedString(
                    str(pg_password)
                )
                vault_data_changed = True
            zabbix_admin_password = first_present(
                secret_values.get("admin_password"),
                secret_values.get("zabbix_admin_password"),
                public_values.get("admin_password"),
            )
            zabbix_db_password = first_present(
                secret_values.get("db_password"),
                secret_values.get("zabbix_db_password"),
                public_values.get("db_password"),
            )
            zabbix_db_root_password = first_present(
                secret_values.get("db_root_password"),
                secret_values.get("zabbix_db_root_password"),
                public_values.get("db_root_password"),
            )
            if zabbix_admin_password and str(zabbix_admin_password).strip():
                if str(zabbix_admin_password).strip() == "zabbix":
                    raise SystemExit(
                        "zabbix: admin_password must not be the upstream default "
                        "'zabbix'. Set component_config.zabbix.admin_password."
                    )
                vault_data["zabbix_admin_password"] = QuotedString(
                    str(zabbix_admin_password).strip()
                )
                vault_data_changed = True
            if zabbix_db_password and str(zabbix_db_password).strip():
                vault_data["zabbix_db_password"] = QuotedString(
                    str(zabbix_db_password).strip()
                )
                vault_data_changed = True
            if zabbix_db_root_password and str(zabbix_db_root_password).strip():
                vault_data["zabbix_db_root_password"] = QuotedString(
                    str(zabbix_db_root_password).strip()
                )
                vault_data_changed = True
            if not first_present(
                vault_data.get("zabbix_admin_password"),
                vars_data.get("zabbix_admin_password"),
            ):
                fail_missing_password(
                    "zabbix",
                    "component_config.zabbix.admin_password",
                )
            if not first_present(
                vault_data.get("zabbix_db_password"),
                vars_data.get("zabbix_db_password"),
            ):
                fail_missing_password(
                    "zabbix",
                    "component_config.zabbix.db_password",
                )
            if not first_present(
                vault_data.get("zabbix_db_root_password"),
                vars_data.get("zabbix_db_root_password"),
            ):
                fail_missing_password(
                    "zabbix",
                    "component_config.zabbix.db_root_password",
                )
            vars_data_changed = True
            if rhbk_selected_in_preflight(preflight):
                zabbix_issuer, zabbix_realm = rhbk_oidc_issuer_url(preflight, vars_data)
                if zabbix_issuer:
                    vars_data["zabbix_saml_idp_metadata_url"] = (
                        f"{zabbix_issuer}/protocol/saml/descriptor"
                    )
                    vars_data["zabbix_saml_sp_entity_id"] = (
                        "https://"
                        f"{strip_host(ocp_host or vars_data.get('zabbix_hostname') or 'zabbix')}/"
                    )
                if public_values.get("saml_enabled") is not None:
                    vars_data["zabbix_saml_enabled"] = as_bool(
                        public_values.get("saml_enabled"), True
                    )
                elif public_values.get("oidc_enabled") is not None:
                    vars_data["zabbix_saml_enabled"] = as_bool(
                        public_values.get("oidc_enabled"), True
                    )
                else:
                    vars_data["zabbix_saml_enabled"] = True
                vars_data.setdefault("components_env", {}).setdefault("zabbix", {})
                vars_data["components_env"]["zabbix"]["saml_enabled"] = vars_data[
                    "zabbix_saml_enabled"
                ]
                vars_data_changed = True

        if component == "dev_hub":
            ocp_host = first_present(public_values.get("hostname"))
            if ocp_host:
                host_clean = re.sub(
                    r"^https?://", "", str(ocp_host)
                ).split("/")[0].strip()
                if host_clean:
                    vars_data["dev_hub_hostname"] = host_clean
                    vars_data["hostname"] = host_clean
                    vars_data.setdefault("components_env", {}).setdefault("dev_hub", {})
                    vars_data["components_env"]["dev_hub"]["hostname"] = host_clean
                    vars_data_changed = True
            gitlab_host = first_present(public_values.get("gitlab_host"))
            if gitlab_host:
                gitlab_clean = re.sub(
                    r"^https?://", "", str(gitlab_host)
                ).split("/")[0].strip()
                if gitlab_clean:
                    vars_data.setdefault("components_env", {}).setdefault("dev_hub", {})
                    vars_data["components_env"]["dev_hub"]["gitlab_host"] = gitlab_clean
                    vars_data_changed = True
            rhbk_cfg = (preflight.get("component_config") or {}).get("rhbk") or {}
            dev_realm = first_present(
                rhbk_cfg.get("realm"),
                public_values.get("keycloak_realm"),
                env_label_suffix(preflight.get("environment")),
            )
            rhbk_host = strip_host(
                first_present(
                    rhbk_cfg.get("hostname"),
                    ((preflight.get("openshift") or {}).get("apps_domain")
                     and f"keycloak.{((preflight.get('openshift') or {}).get('apps_domain'))}"),
                )
            )
            if rhbk_host:
                vars_data["keycloak_hostname"] = rhbk_host
                vars_data["rhbk_hostname"] = rhbk_host
                vars_data["ocp_rhbk_hostname"] = rhbk_host
                vars_data.setdefault("components_env", {}).setdefault("dev_hub", {})
                vars_data["components_env"]["dev_hub"]["keycloak_hostname"] = rhbk_host
                vars_data_changed = True
            dev_client = (
                preflight_oidc.resolve_dev_hub_keycloak_client_id_from_config(
                    public_values
                )
                or preflight_oidc.load_default_client_ids().get("dev_hub", "rhdh")
            )
            dev_instance = first_present(public_values.get("instance_name"), "devhub")
            if dev_realm:
                vars_data["dev_hub_keycloak_realm"] = str(dev_realm)
                vars_data.setdefault("components_env", {}).setdefault("dev_hub", {})
                vars_data["components_env"]["dev_hub"]["keycloak_realm"] = str(dev_realm)
                vars_data_changed = True
            if dev_client:
                vars_data["dev_hub_keycloak_client_id"] = str(dev_client)
                vars_data.setdefault("components_env", {}).setdefault("dev_hub", {})
                vars_data["components_env"]["dev_hub"]["keycloak_client_id"] = str(dev_client)
                vars_data.setdefault("component_config", {}).setdefault("dev_hub", {})
                vars_data["component_config"]["dev_hub"]["keycloak_client_id"] = str(
                    dev_client
                )
                vars_data_changed = True
            # Pre-Phase-2 preset leftover; the role reads keycloak_client_id only.
            if vars_data.pop("oidc_client_id", None) is not None:
                vars_data_changed = True
            env_hub = (vars_data.get("components_env") or {}).get("dev_hub")
            if isinstance(env_hub, dict):
                env_hub.pop("oidc_client_id", None)
            cfg_hub = (vars_data.get("component_config") or {}).get("dev_hub")
            if isinstance(cfg_hub, dict):
                if cfg_hub.pop("oidc_client_id", None) is not None:
                    vars_data_changed = True
            if dev_instance:
                vars_data["dev_hub_instance_name"] = str(dev_instance)
                vars_data["components_env"]["dev_hub"]["instance_name"] = str(dev_instance)
                vars_data_changed = True
            catalog_url = first_present(public_values.get("catalog_url"))
            if catalog_url:
                vars_data["dev_hub_catalog_url"] = str(catalog_url)
                vars_data["components_env"]["dev_hub"]["catalog_url"] = str(catalog_url)
                vars_data_changed = True
            oidc_secret = first_present(public_values.get("oidc_client_secret"))
            if oidc_secret:
                vars_data["dev_hub_oidc_client_secret"] = vault_ref(
                    "vault_dev_hub_oidc_client_secret")
                vault_data["vault_dev_hub_oidc_client_secret"] = QuotedString(str(oidc_secret))
                vars_data_changed = True
            gitlab_token = first_present(
                public_values.get("gitlab_token"),
                ((preflight.get("component_config") or {}).get("dev_hub") or {}).get(
                    "gitlab_token"
                ),
                (preflight.get("git") or {}).get("token"),
            )
            if gitlab_token:
                vars_data["dev_hub_gitlab_token"] = vault_ref("vault_dev_hub_gitlab_token")
                vault_data["vault_dev_hub_gitlab_token"] = QuotedString(str(gitlab_token))
                vars_data_changed = True

        if component == "quay":
            quay_host = first_present(public_values.get("hostname"))
            if quay_host:
                host_clean = re.sub(
                    r"^https?://", "", str(quay_host)
                ).split("/")[0].strip()
                if host_clean:
                    vars_data["ocp_quay_hostname"] = host_clean
                    vars_data["quay_hostname"] = host_clean
                    vars_data["hostname"] = host_clean
                    vars_data.setdefault("components_env", {}).setdefault("quay", {})
                    vars_data["components_env"]["quay"]["hostname"] = host_clean
                    vars_data_changed = True
            quay_admin_user = first_present(
                public_values.get("admin_user"),
                "quayadmin",
            )
            vars_data["ocp_quay_admin_user"] = str(quay_admin_user)
            vars_data["quay_admin_user"] = str(quay_admin_user)
            vars_data.setdefault("components_env", {}).setdefault("quay", {})
            vars_data["components_env"]["quay"]["admin_user"] = str(quay_admin_user)
            vars_data_changed = True
            quay_admin_password = first_present(
                secret_values.get("admin_password"),
                public_values.get("admin_password"),
            )
            if not quay_admin_password and not first_present(
                vars_data.get("quay_admin_password"),
                vars_data.get("ocp_quay_admin_password"),
                vault_data.get("vault_ocp_quay_admin_password"),
                vault_data.get("quay_admin_password"),
            ):
                fail_missing_password(
                    "Quay",
                    "component_config.quay.admin_password",
                )
            if quay_admin_password:
                vars_data["ocp_quay_admin_password"] = vault_ref(
                    "vault_ocp_quay_admin_password"
                )
                vars_data["quay_admin_password"] = vault_ref(
                    "vault_ocp_quay_admin_password"
                )
                vault_data["vault_ocp_quay_admin_password"] = QuotedString(
                    str(quay_admin_password)
                )
                vault_data["ocp_quay_admin_password"] = QuotedString(
                    str(quay_admin_password)
                )
                vault_data["quay_admin_password"] = QuotedString(
                    str(quay_admin_password)
                )
                vault_data_changed = True
            quay_image = first_present(
                public_values.get("image"),
                public_values.get("quay_image"),
            )
            if quay_image:
                vars_data["ocp_quay_image"] = str(quay_image)
                vars_data["quay_image"] = str(quay_image)
                vars_data.setdefault("components_env", {}).setdefault("quay", {})
                vars_data["components_env"]["quay"]["image"] = str(quay_image)
                vars_data_changed = True
            redis_image = first_present(public_values.get("redis_image"))
            if redis_image:
                vars_data["ocp_quay_redis_image"] = str(redis_image)
                vars_data["quay_redis_image"] = str(redis_image)
                vars_data.setdefault("components_env", {}).setdefault("quay", {})
                vars_data["components_env"]["quay"]["redis_image"] = str(redis_image)
                vars_data_changed = True
            if public_values.get("oidc_enabled") is not None:
                vars_data["quay_oidc_enabled"] = as_bool(
                    public_values.get("oidc_enabled"), True
                )
                vars_data_changed = True
            if public_values.get("oidc_client_id"):
                vars_data["quay_oidc_client_id"] = str(public_values.get("oidc_client_id"))
                vars_data_changed = True
            if public_values.get("keycloak_realm"):
                vars_data["quay_keycloak_realm"] = str(public_values.get("keycloak_realm"))
                vars_data_changed = True
            oidc_secret = first_present(
                secret_values.get("oidc_client_secret"),
                public_values.get("oidc_client_secret"),
            )
            if oidc_secret and not as_bool(
                public_values.get("fetch_oidc_secret_from_rhbk"), True
            ):
                vars_data["quay_oidc_client_secret"] = vault_ref(
                    "vault_quay_oidc_client_secret"
                )
                vault_data["vault_quay_oidc_client_secret"] = QuotedString(str(oidc_secret))
                vault_data_changed = True
            quay_issuer, quay_realm = rhbk_oidc_issuer_url(preflight, vars_data)
            if quay_issuer:
                vars_data["quay_oidc_issuer_url"] = quay_issuer
                vars_data.setdefault("components_env", {}).setdefault("quay", {})
                vars_data["components_env"]["quay"]["oidc_issuer_url"] = quay_issuer
                vars_data_changed = True
            if str(vars_data.get("quay_oidc_issuer_url", "")).strip() == "":
                vars_data.pop("quay_oidc_issuer_url", None)
                if "quay" in vars_data.get("components_env", {}):
                    vars_data["components_env"]["quay"].pop("oidc_issuer_url", None)
            quay_opts = [
                str(item).lower()
                for item in (
                    (preflight.get("component_options") or {}).get("quay") or []
                )
            ]
            use_minio = (
                "minio" in quay_opts
                or as_bool(public_values.get("use_minio"), False)
                or str(public_values.get("storage_backend") or "").strip().lower()
                == "minio"
            )
            vars_data["ocp_quay_storage_backend"] = "minio" if use_minio else "local"
            vars_data["quay_storage_backend"] = vars_data["ocp_quay_storage_backend"]
            vars_data.setdefault("components_env", {}).setdefault("quay", {})
            vars_data["components_env"]["quay"]["storage_backend"] = vars_data[
                "ocp_quay_storage_backend"
            ]
            vars_data_changed = True
            if use_minio:
                minio_cfg = (preflight.get("component_config") or {}).get("minio") or {}
                minio_ns = first_present(
                    public_values.get("s3_minio_namespace"),
                    minio_cfg.get("namespace"),
                    minio_cfg.get("name_space"),
                    "minio",
                )
                s3_host = first_present(
                    public_values.get("s3_hostname"),
                    f"minio.{minio_ns}.svc",
                )
                if s3_host:
                    vars_data["ocp_quay_s3_hostname"] = str(s3_host)
                    vars_data["quay_s3_hostname"] = str(s3_host)
                vars_data["ocp_quay_s3_port"] = int(
                    first_present(public_values.get("s3_port"), 9000)
                )
                vars_data["ocp_quay_s3_is_secure"] = as_bool(
                    public_values.get("s3_is_secure"), False
                )
                vars_data["ocp_quay_s3_bucket"] = str(
                    first_present(public_values.get("s3_bucket"), "quay")
                )
                vars_data["ocp_quay_s3_minio_namespace"] = str(minio_ns)
                access_key = first_present(
                    public_values.get("s3_access_key"),
                    minio_cfg.get("root_user"),
                    "minioadmin",
                )
                if access_key:
                    vars_data["ocp_quay_s3_access_key"] = str(access_key)
                    vars_data["quay_s3_access_key"] = str(access_key)
                secret_key = first_present(
                    secret_values.get("s3_secret_key"),
                    public_values.get("s3_secret_key"),
                    minio_cfg.get("root_password"),
                    ((preflight.get("component_config") or {}).get("minio") or {}).get(
                        "root_password"
                    ),
                )
                if not secret_key and not first_present(
                    vars_data.get("quay_s3_secret_key"),
                    vault_data.get("vault_ocp_quay_s3_secret_key"),
                ):
                    fail_missing_password(
                        "Quay (MinIO-backed storage)",
                        "component_config.quay.s3_secret_key or component_config.minio.root_password",
                    )
                if secret_key:
                    vars_data["ocp_quay_s3_secret_key"] = vault_ref(
                        "vault_ocp_quay_s3_secret_key"
                    )
                    vars_data["quay_s3_secret_key"] = vault_ref(
                        "vault_ocp_quay_s3_secret_key"
                    )
                    vault_data["vault_ocp_quay_s3_secret_key"] = QuotedString(
                        str(secret_key)
                    )
                    vault_data_changed = True

        if component == "minio":
            console_host = first_present(
                public_values.get("console_hostname"),
                public_values.get("hostname"),
            )
            api_host = first_present(public_values.get("api_hostname"))
            if console_host:
                host_clean = re.sub(
                    r"^https?://", "", str(console_host)
                ).split("/")[0].strip()
                if host_clean:
                    vars_data["minio_console_hostname"] = host_clean
                    vars_data["hostname"] = host_clean
                    vars_data.setdefault("components_env", {}).setdefault("minio", {})
                    vars_data["components_env"]["minio"]["console_hostname"] = host_clean
                    vars_data["components_env"]["minio"]["hostname"] = host_clean
                    vars_data_changed = True
            if api_host:
                api_clean = re.sub(
                    r"^https?://", "", str(api_host)
                ).split("/")[0].strip()
                if api_clean:
                    vars_data["minio_api_hostname"] = api_clean
                    vars_data.setdefault("components_env", {}).setdefault("minio", {})
                    vars_data["components_env"]["minio"]["api_hostname"] = api_clean
                    vars_data_changed = True
            if public_values.get("storage"):
                if apply_storage_var(
                    vars_data,
                    "minio",
                    preflight,
                    public_values["storage"],
                    vars_data_changed,
                ):
                    vars_data_changed = True
            rhbk_cfg = (preflight.get("component_config") or {}).get("rhbk") or {}
            minio_realm = first_present(
                public_values.get("keycloak_realm"),
                rhbk_cfg.get("realm"),
                rhbk_cfg.get("rhbk_realm"),
                vars_data.get("ocp_rhbk_realm"),
                vars_data.get("rhbk_realm"),
                env_label_suffix(preflight.get("environment")),
            )
            if minio_realm:
                vars_data["minio_keycloak_realm"] = str(minio_realm)
                vars_data.setdefault("components_env", {}).setdefault("minio", {})
                vars_data["components_env"]["minio"]["keycloak_realm"] = str(minio_realm)
                vars_data_changed = True
            minio_issuer, _minio_realm_from_rhbk = rhbk_oidc_issuer_url(preflight, vars_data)
            minio_discovery = preflight_oidc.resolve_minio_oidc_discovery_url(
                preflight, selected_components, vars_data
            )
            if not minio_discovery and minio_issuer:
                minio_discovery = preflight_oidc.ensure_minio_oidc_discovery_url(
                    minio_issuer
                )
            if minio_issuer:
                vars_data["minio_oidc_issuer"] = minio_issuer
                vars_data.setdefault("components_env", {}).setdefault("minio", {})
                vars_data["components_env"]["minio"]["oidc_issuer"] = minio_issuer
                vars_data.setdefault("component_config", {}).setdefault("minio", {})
                vars_data["component_config"]["minio"]["oidc_issuer"] = minio_issuer
                vars_data_changed = True
            if minio_discovery:
                vars_data["minio_oidc_config_url"] = minio_discovery
                vars_data.setdefault("components_env", {}).setdefault("minio", {})
                vars_data["components_env"]["minio"]["oidc_config_url"] = minio_discovery
                vars_data.setdefault("component_config", {}).setdefault("minio", {})
                vars_data["component_config"]["minio"]["oidc_config_url"] = (
                    minio_discovery
                )
                vars_data_changed = True
            oidc = public_values.get("oidc") if isinstance(
                public_values.get("oidc"), dict
            ) else {}
            minio_id = preflight_oidc.resolve_minio_oidc_client_id_from_config(
                public_values
            )
            if not minio_id:
                oidc_enabled_raw = public_values.get("oidc_enabled")
                if oidc_enabled_raw is None:
                    oidc_enabled_raw = oidc.get("enabled")
                if oidc_enabled_raw is not None and as_bool(oidc_enabled_raw, True):
                    minio_id = preflight_oidc.load_default_client_ids().get(
                        "minio", "minio"
                    )
            if minio_id:
                vars_data["minio_oidc_client_id"] = str(minio_id)
                vars_data.setdefault("components_env", {}).setdefault("minio", {})
                vars_data["components_env"]["minio"]["oidc_client_id"] = str(minio_id)
                vars_data.setdefault("component_config", {}).setdefault("minio", {})
                vars_data["component_config"]["minio"]["oidc_client_id"] = str(minio_id)
                vars_data_changed = True
            minio_managed = preflight_oidc.minio_keycloak_is_managed(
                preflight, public_values
            )
            vars_data["minio_oidc_create_keycloak_client"] = minio_managed
            vars_data.setdefault("components_env", {}).setdefault("minio", {})
            vars_data["components_env"]["minio"]["minio_oidc_create_keycloak_client"] = (
                minio_managed
            )
            if not minio_managed:
                # Unmanaged: no client create/update and no mapper changes.
                vars_data["minio_oidc_create_policy_mapper"] = False
                vars_data["components_env"]["minio"]["minio_oidc_create_policy_mapper"] = (
                    False
                )
            else:
                mapper_raw = public_values.get("minio_oidc_create_policy_mapper")
                if mapper_raw is None:
                    mapper_raw = oidc.get("create_policy_mapper")
                mapper = True if mapper_raw is None else as_bool(mapper_raw, True)
                vars_data["minio_oidc_create_policy_mapper"] = mapper
                vars_data["components_env"]["minio"]["minio_oidc_create_policy_mapper"] = (
                    mapper
                )
            vars_data_changed = True
            if oidc:
                oidc_copy = copy.deepcopy(oidc)
                if minio_id:
                    oidc_copy["client_id"] = str(minio_id)
                vars_data.setdefault("components_env", {}).setdefault("minio", {})
                vars_data["components_env"]["minio"]["oidc"] = oidc_copy
                if oidc.get("enabled") is not None:
                    vars_data["minio_oidc_enabled"] = as_bool(oidc.get("enabled"), True)
                vars_data_changed = True
            elif public_values.get("oidc_enabled") is not None:
                vars_data["minio_oidc_enabled"] = as_bool(public_values.get("oidc_enabled"), True)
                vars_data_changed = True
            root_user = first_present(public_values.get("root_user"))
            root_password = first_present(
                secret_values.get("root_password"),
                public_values.get("root_password"),
            )
            if root_user:
                vars_data["minio_root_user"] = str(root_user)
                vars_data_changed = True
            if root_password:
                vars_data["minio_root_password"] = vault_ref("vault_minio_root_password")
                vault_data["vault_minio_root_password"] = QuotedString(str(root_password))
                vars_data_changed = True
            elif not first_present(
                vault_data.get("vault_minio_root_password"),
                vault_data.get("minio_root_password"),
            ):
                fail_missing_password(
                    "MinIO",
                    "component_config.minio.root_password",
                )
            oidc_secret = first_present(
                public_values.get("oidc_client_secret"),
                (oidc or {}).get("client_secret"),
            )
            if oidc_secret:
                vars_data["minio_oidc_client_secret"] = vault_ref("vault_minio_oidc_client_secret")
                vault_data["vault_minio_oidc_client_secret"] = QuotedString(str(oidc_secret))
                vars_data_changed = True

        if component == "bookstack":
            route_host = first_present(
                public_values.get("route_host"),
                public_values.get("hostname"),
            )
            if route_host:
                route_clean = re.sub(
                    r"^https?://", "", str(route_host)
                ).split("/")[0].strip()
                if route_clean:
                    vars_data["bookstack_route_host"] = route_clean
                    vars_data["hostname"] = route_clean
                    vars_data.setdefault("components_env", {}).setdefault("bookstack", {})
                    vars_data["components_env"]["bookstack"]["route_host"] = route_clean
                    vars_data["components_env"]["bookstack"]["hostname"] = route_clean
                    vars_data_changed = True
            bookstack_issuer, _bookstack_realm = rhbk_oidc_issuer_url(preflight, vars_data)
            if bookstack_issuer:
                vars_data["bookstack_oidc_issuer"] = bookstack_issuer
                vars_data["oidc_issuer"] = bookstack_issuer
                vars_data.setdefault("components_env", {}).setdefault("bookstack", {})
                vars_data["components_env"]["bookstack"]["oidc_issuer"] = bookstack_issuer
                vars_data.setdefault("component_config", {}).setdefault("bookstack", {})
                vars_data["component_config"]["bookstack"]["oidc_issuer"] = bookstack_issuer
                vars_data_changed = True
            if public_values.get("oidc_client_id"):
                vars_data["bookstack_oidc_client_id"] = str(public_values["oidc_client_id"])
                vars_data_changed = True
            if public_values.get("oidc_enabled") is not None:
                vars_data["bookstack_oidc_enabled"] = as_bool(
                    public_values.get("oidc_enabled"), True)
                vars_data_changed = True
            bookstack_oidc_secret = first_present(
                secret_values.get("oidc_client_secret"),
                public_values.get("oidc_client_secret"),
            )
            if bookstack_oidc_secret:
                vars_data["bookstack_oidc_client_secret"] = vault_ref(
                    "vault_bookstack_oidc_client_secret")
                vault_data["vault_bookstack_oidc_client_secret"] = QuotedString(
                    str(bookstack_oidc_secret))
                vault_data_changed = True

        if component == "netbox":
            if public_values.get("namespace"):
                vars_data["netbox_namespace"] = public_values["namespace"]
                vars_data["netbox_oidc_namespace"] = public_values["namespace"]
                vars_data_changed = True
            ocp_host = first_present(public_values.get("hostname"))
            if ocp_host:
                host_clean = re.sub(
                    r"^https?://", "", str(ocp_host)
                ).split("/")[0].strip()
                if host_clean:
                    vars_data["hostname"] = host_clean
                    vars_data.setdefault("components_env", {}).setdefault("netbox", {})
                    vars_data["components_env"]["netbox"]["hostname"] = host_clean
                    vars_data_changed = True
            netbox_issuer, _netbox_realm = rhbk_oidc_issuer_url(preflight, vars_data)
            if netbox_issuer:
                vars_data["netbox_oidc_issuer"] = netbox_issuer
                vars_data["oidc_issuer"] = netbox_issuer
                vars_data.setdefault("components_env", {}).setdefault("netbox", {})
                vars_data["components_env"]["netbox"]["oidc_issuer"] = netbox_issuer
                vars_data.setdefault("component_config", {}).setdefault("netbox", {})
                vars_data["component_config"]["netbox"]["oidc_issuer"] = netbox_issuer
                vars_data_changed = True
            if public_values.get("oidc_client_id"):
                vars_data["netbox_oidc_client_id"] = str(public_values["oidc_client_id"])
                vars_data_changed = True
            if public_values.get("oidc_enabled") is not None:
                vars_data["netbox_oidc_enabled"] = as_bool(public_values.get("oidc_enabled"), True)
                vars_data_changed = True
            netbox_oidc_secret = first_present(
                secret_values.get("oidc_client_secret"),
                public_values.get("oidc_client_secret"),
            )
            if netbox_oidc_secret:
                vars_data["netbox_oidc_client_secret"] = vault_ref(
                    "vault_netbox_oidc_client_secret")
                vault_data["vault_netbox_oidc_client_secret"] = QuotedString(
                    str(netbox_oidc_secret))
                vault_data_changed = True

        if component == "rhbk":
            vars_data.setdefault("components_env", {}).setdefault("rhbk", {})
            # Authoritative selection list for orchestrator / JT gates:
            # - explicit nonempty → those options
            # - explicit [] → no operations (never invent install)
            # - missing rhbk key (legacy) → ["install"]
            _opts_root = preflight.get("component_options")
            if not isinstance(_opts_root, dict) or "rhbk" not in _opts_root:
                rhbk_options = None  # legacy missing
                rhbk_opts_lower = []
                _rhbk_selected_options = ["install"]
            else:
                rhbk_options = _opts_root.get("rhbk")
                if not isinstance(rhbk_options, list):
                    rhbk_opts_lower = []
                    _rhbk_selected_options = ["install"]
                else:
                    rhbk_opts_lower = [
                        str(x).strip().lower()
                        for x in rhbk_options
                        if str(x).strip()
                    ]
                    _rhbk_selected_options = list(dict.fromkeys(rhbk_opts_lower))
            vars_data["rhbk_selected_options"] = _rhbk_selected_options
            vars_data["components_env"]["rhbk"]["rhbk_selected_options"] = (
                _rhbk_selected_options
            )
            vars_data_changed = True
            # UI always ships standalone_* form defaults — only honor them when
            # the standalone option is explicitly selected (same as Grafana/GitLab).
            rhbk_standalone_selected = "standalone" in rhbk_opts_lower
            if rhbk_standalone_selected:
                vars_data["install_rhbk_platform"] = "rhel"
                vars_data["rhbk_platform"] = "rhel"
                vars_data["components_env"]["rhbk"]["install_rhbk_platform"] = "rhel"
                vars_data["components_env"]["rhbk"]["rhbk_platform"] = "rhel"
                vars_data_changed = True
            else:
                purge_standalone_install_vars(vars_data, "rhbk")
                vars_data["install_rhbk_platform"] = "openshift"
                vars_data["rhbk_platform"] = "openshift"
                vars_data["components_env"]["rhbk"]["install_rhbk_platform"] = "openshift"
                vars_data["components_env"]["rhbk"]["rhbk_platform"] = "openshift"
                vars_data_changed = True
            env_suffix = env_label_suffix(preflight.get("environment"))
            apps_domain = str(
                ((preflight.get("openshift") or {}).get("apps_domain")) or ""
            ).strip()
            if public_values.get("storage"):
                vars_data["components_env"]["rhbk"]["storage"] = public_values["storage"]
            _rhbk_existing_ops = {
                "client",
                "realm",
                "idp",
                "federation",
                "group_mapper",
                "client_scopes",
                "client_mappers",
            }
            _explicit_realm = str(public_values.get("realm") or "").strip()
            if _rhbk_existing_ops.intersection(rhbk_opts_lower):
                if not _explicit_realm:
                    raise SystemExit(
                        "RHBK Client (and other existing-Keycloak operations) need "
                        "component_config.rhbk.realm set to the existing realm name. "
                        "Realm creation being unselected does not remove this field. "
                        "Nothing was generated."
                    )
                _realm = _explicit_realm
            else:
                _realm = str(
                    first_present(
                        _explicit_realm or None,
                        env_suffix if preflight.get("environment") else None,
                    )
                    or ""
                )
            vars_data["rhbk_realm"] = _realm
            vars_data["ocp_rhbk_realm"] = _realm
            vars_data["components_env"]["rhbk"]["rhbk_realm"] = _realm
            vars_data["components_env"]["rhbk"]["ocp_rhbk_realm"] = _realm
            vars_data["components_env"]["rhbk"]["realm"] = _realm
            # Always enable realms by default (OIDC apps fail with "Realm not enabled").
            _realm_enabled = as_bool(
                first_present(
                    public_values.get("realm_enabled"),
                    public_values.get("rhbk_enabled"),
                    True,
                ),
                True,
            )
            vars_data["rhbk_enabled"] = _realm_enabled
            vars_data["components_env"]["rhbk"]["rhbk_enabled"] = _realm_enabled
            vars_data["components_env"]["rhbk"]["realm_enabled"] = _realm_enabled
            vars_data_changed = True
            _rhbk_host = strip_host(
                first_present(
                    public_values.get("standalone_hostname")
                    if rhbk_standalone_selected
                    else None,
                    public_values.get("hostname"),
                    f"keycloak.{apps_domain}" if apps_domain else None,
                )
            )
            # Existing Keycloak Skip TLS. Unset verifies certificates.
            # Role default rhbk_verify_ssl is false; generation must write the
            # form value so Test Connection and execution stay aligned.
            _rhbk_skip_tls = as_bool(public_values.get("skip_tls_verify"), False)
            vars_data["rhbk_skip_tls_verify"] = _rhbk_skip_tls
            vars_data["rhbk_verify_ssl"] = not _rhbk_skip_tls
            vars_data["components_env"]["rhbk"]["skip_tls_verify"] = _rhbk_skip_tls
            vars_data["components_env"]["rhbk"]["rhbk_verify_ssl"] = not _rhbk_skip_tls
            vars_data_changed = True
            if _rhbk_host:
                vars_data["components_env"]["rhbk"]["hostname"] = _rhbk_host
                # Federation / IdP / mapper / OIDC roles share this host.
                vars_data["rhbk_hostname"] = _rhbk_host
                vars_data["rhbk_host"] = _rhbk_host
                vars_data["ocp_rhbk_hostname"] = _rhbk_host
                vars_data["rhbk_url"] = f"https://{_rhbk_host}"
                vars_data["keycloak_login_events_keycloak_url"] = f"https://{_rhbk_host}"
                vars_data["components_env"]["rhbk"]["rhbk_hostname"] = _rhbk_host
                vars_data["components_env"]["rhbk"]["rhbk_host"] = _rhbk_host
                vars_data["components_env"]["rhbk"]["ocp_rhbk_hostname"] = _rhbk_host
                vars_data["components_env"]["rhbk"]["rhbk_url"] = f"https://{_rhbk_host}"
                vars_data_changed = True
            # Native RHBK user-event metrics (keycloak_user_events_total).
            _event_metrics = as_bool(
                first_present(
                    public_values.get("event_metrics_user_enabled"),
                    public_values.get("rhbk_event_metrics_user_enabled"),
                    False,
                ),
                False,
            )
            vars_data["install_rhbk_event_metrics_user_enabled"] = _event_metrics
            vars_data["rhbk_event_metrics_user_enabled"] = _event_metrics
            vars_data["event_metrics_user_enabled"] = _event_metrics
            vars_data["components_env"]["rhbk"][
                "event_metrics_user_enabled"
            ] = _event_metrics
            vars_data["components_env"]["rhbk"][
                "rhbk_event_metrics_user_enabled"
            ] = _event_metrics
            vars_data["install_rhbk_metrics_enabled"] = True
            vars_data["rhbk_metrics_enabled"] = True
            # Admin event-store exporter (username labels). Default off.
            # Explicit true in this run's preflight only — never leave a stale
            # vars_rhbk.yml true when the checkbox is absent/false.
            _login_exporter = as_bool(
                first_present(
                    public_values.get("login_events_exporter_enabled"),
                    public_values.get("keycloak_login_events_exporter_enabled"),
                ),
                False,
            )
            vars_data["keycloak_login_events_exporter_enabled"] = bool(_login_exporter)
            vars_data["components_env"]["rhbk"][
                "keycloak_login_events_exporter_enabled"
            ] = bool(_login_exporter)
            vars_data["keycloak_login_events_realms"] = _realm
            vars_data["components_env"]["rhbk"][
                "keycloak_login_events_realms"
            ] = _realm
            vars_data_changed = True
            _admin_user = str(
                first_present(
                    public_values.get("admin_user"),
                    public_values.get("standalone_admin_user"),
                    "admin",
                )
                or "admin"
            )
            vars_data["rhbk_admin_user"] = _admin_user
            vars_data["ocp_rhbk_admin_user"] = _admin_user
            vars_data["components_env"]["rhbk"]["rhbk_admin_user"] = _admin_user
            vars_data["components_env"]["rhbk"]["ocp_rhbk_admin_user"] = _admin_user
            # vault_rhbk.yml loads after vars_rhbk.yml and pins ``admin`` by default; keep
            # the user the form set so it is not overridden (and paired with its password).
            vault_data["rhbk_admin_user"] = _admin_user
            vault_data["ocp_rhbk_admin_user"] = _admin_user
            vault_data_changed = True
            _admin_password = first_present(
                secret_values.get("admin_password"),
                secret_values.get("standalone_admin_password"),
            )
            if _admin_password is not None and str(_admin_password).strip():
                vars_data["rhbk_admin_password"] = vault_ref("vault_rhbk_admin_password")
                vars_data["ocp_rhbk_admin_password"] = vault_ref("vault_rhbk_admin_password")
                vault_data["vault_rhbk_admin_password"] = QuotedString(str(_admin_password))
                vault_data["rhbk_admin_password"] = QuotedString(str(_admin_password))
                vault_data["ocp_rhbk_admin_password"] = QuotedString(str(_admin_password))
                vault_data_changed = True
            # Explicit Install (alone or with realm/client/…) always validates
            # installation requirements. Realm/client/idp-only against an existing
            # Keycloak may reuse vault from a prior install and does not require
            # a database password. Empty options keep the historic "installing"
            # default so CLI runs without options still validate admin.
            _rhbk_explicit_install = "install" in rhbk_opts_lower
            _rhbk_installing = (
                rhbk_standalone_selected
                or _rhbk_explicit_install
                or not bool(_rhbk_existing_ops.intersection(rhbk_opts_lower))
            )
            if _rhbk_installing and not first_present(
                vault_data.get("vault_rhbk_admin_password"),
                vault_data.get("rhbk_admin_password"),
                vars_data.get("rhbk_admin_password"),
            ):
                fail_missing_password(
                    "rhbk",
                    "component_config.rhbk.admin_password",
                )
            _db_user = first_present(
                public_values.get("db_user"),
                public_values.get("rhbk_db_user"),
            )
            if _db_user is not None and str(_db_user).strip():
                vars_data["rhbk_db_user"] = str(_db_user).strip()
                vars_data["ocp_rhbk_db_user"] = str(_db_user).strip()
                vars_data["components_env"]["rhbk"]["rhbk_db_user"] = str(
                    _db_user
                ).strip()
                vars_data_changed = True
            _pg_size = first_present(
                public_values.get("postgres_storage_size"),
                public_values.get("db_storage_size"),
            )
            if _pg_size is not None and str(_pg_size).strip():
                vars_data["postgres_storage_size"] = str(_pg_size).strip()
                vars_data["components_env"]["rhbk"]["postgres_storage_size"] = str(
                    _pg_size
                ).strip()
                vars_data_changed = True
            # Database password: Quay-style. Custom value → vault. Blank on
            # install is allowed — install_rhbk resolves (reuse Secret / generate).
            # Configuration-only ops never require a database password.
            _db_password = first_present(
                secret_values.get("db_password"),
                secret_values.get("rhbk_db_password"),
                public_values.get("db_password"),
                public_values.get("rhbk_db_password"),
            )
            if _db_password is not None and str(_db_password).strip():
                if str(_db_password).strip() in ("changeme-db", "change-me-db"):
                    raise SystemExit(
                        "rhbk: db_password must not be the historic default "
                        "'changeme-db'. Set component_config.rhbk.db_password "
                        "to a custom value, or leave it blank for automatic "
                        "management (reuse existing Secret or generate once)."
                    )
                vars_data["rhbk_db_password"] = vault_ref("vault_rhbk_db_password")
                vars_data["ocp_rhbk_db_password"] = vault_ref("vault_rhbk_db_password")
                vault_data["vault_rhbk_db_password"] = QuotedString(str(_db_password).strip())
                vault_data["rhbk_db_password"] = QuotedString(str(_db_password).strip())
                vault_data_changed = True

            # TLS mode from preflight (edge default; cert-manager or manual PEM opt-in).
            tls_mode = str(
                first_present(public_values.get("tls_mode"), "edge")
            ).strip().lower()
            if tls_mode not in ("edge", "cert_manager", "ingress_copy", "manual"):
                tls_mode = "edge"
            use_cm = as_bool(public_values.get("cert_manager"), tls_mode == "cert_manager")
            use_ingress = as_bool(
                public_values.get("ocp_rhbk_use_default_ingress_cert"),
                tls_mode == "ingress_copy",
            )
            _ocp_tls_crt = first_present(
                secret_values.get("tls_crt"),
                public_values.get("tls_crt"),
            )
            _ocp_tls_key = first_present(
                secret_values.get("tls_key"),
                public_values.get("tls_key"),
            )
            use_manual = tls_mode == "manual" or (
                not use_cm
                and not use_ingress
                and _ocp_tls_crt
                and _ocp_tls_key
                and str(_ocp_tls_crt).strip()
                and str(_ocp_tls_key).strip()
            )
            use_edge = as_bool(
                public_values.get("ocp_rhbk_http_edge"),
                tls_mode == "edge" or (not use_cm and not use_ingress and not use_manual),
            )
            if use_cm:
                tls_mode = "cert_manager"
                use_ingress = False
                use_edge = False
                use_manual = False
            elif use_ingress:
                tls_mode = "ingress_copy"
                use_cm = False
                use_edge = False
                use_manual = False
            elif use_manual:
                tls_mode = "manual"
                use_cm = False
                use_ingress = False
                use_edge = False
            else:
                tls_mode = "edge"
                use_cm = False
                use_ingress = False
                use_manual = False
                use_edge = True
            vars_data["tls_mode"] = tls_mode
            vars_data["cert_manager"] = use_cm
            vars_data["ocp_rhbk_http_edge"] = use_edge
            vars_data["ocp_rhbk_use_default_ingress_cert"] = use_ingress
            vars_data["components_env"]["rhbk"]["tls_mode"] = tls_mode
            vars_data["components_env"]["rhbk"]["cert_manager"] = use_cm
            vars_data["components_env"]["rhbk"]["ocp_rhbk_http_edge"] = use_edge
            vars_data["components_env"]["rhbk"]["ocp_rhbk_use_default_ingress_cert"] = use_ingress
            if use_manual and _ocp_tls_crt and _ocp_tls_key:
                vars_data["tls_crt"] = vault_ref("vault_rhbk_tls_crt")
                vars_data["tls_key"] = vault_ref("vault_rhbk_tls_key")
                vault_data["vault_rhbk_tls_crt"] = QuotedString(str(_ocp_tls_crt))
                vault_data["vault_rhbk_tls_key"] = QuotedString(str(_ocp_tls_key))
                vault_data["tls_crt"] = QuotedString(str(_ocp_tls_crt))
                vault_data["tls_key"] = QuotedString(str(_ocp_tls_key))
                vault_data_changed = True
            issuer_kind = first_present(
                public_values.get("ocp_rhbk_issuer_kind"),
                public_values.get("issuer_kind"),
                "ClusterIssuer",
            )
            issuer_name = first_present(
                public_values.get("ocp_rhbk_issuer_name"),
                public_values.get("issuer_name"),
                "idm-acme",
            )
            if issuer_kind:
                vars_data["ocp_rhbk_issuer_kind"] = str(issuer_kind)
            if issuer_name:
                vars_data["ocp_rhbk_issuer_name"] = str(issuer_name)
            clients = public_values.get("clients")
            if not isinstance(clients, list):
                clients = []
            # Rebuild ADO-managed clients from the current preflight list, then
            # merge with prior rhbk_clients so user-managed rows survive regen.
            # ADO-owned rows that leave the managed set are dropped from
            # group_vars (Deploy RHBK Client stops updating them) but are never
            # deleted from Keycloak by omission alone.
            prior_rhbk_clients = vars_data.get("rhbk_clients")
            if not isinstance(prior_rhbk_clients, dict):
                prior_rhbk_clients = {}
            newly_managed = {}
            for client in clients:
                if not isinstance(client, dict):
                    continue
                client_id = str(client.get("id") or client.get("client_id") or "").strip()
                if not client_id:
                    continue
                # create_client false: keep the row for app OIDC, do not provision.
                if not preflight_oidc.rhbk_client_is_managed(client):
                    continue
                # MinIO's OIDC playbook owns this client (and its policy mapper).
                # Leaving it in rhbk_clients would double-create/update it.
                if preflight_oidc.minio_role_owns_keycloak_client_id(
                    preflight, selected_components, client_id
                ):
                    continue
                # GitLab has no OIDC role. Do not create or update a GitLab
                # client just because GitLab is selected or a leftover
                # source:gitlab row is still in the preflight list.
                if preflight_oidc.gitlab_keycloak_client_should_not_be_provisioned(
                    preflight, selected_components, client_id, client
                ):
                    continue
                if preflight_oidc.grafana_keycloak_client_should_not_be_provisioned(
                    preflight, selected_components, client_id, client
                ):
                    continue

                def _split(value):
                    if isinstance(value, list):
                        return [
                            str(v).strip() for v in value if str(v).strip()
                        ]
                    return [
                        part.strip()
                        for part in str(value or "")
                        .replace("\n", ",")
                        .split(",")
                        if part.strip()
                    ]
                redirect_uris = _split(client.get("redirect_uris"))
                is_openshift_oidc = preflight_oidc.row_is_openshift_oidc_client(
                    preflight, client_id, client
                )
                if is_openshift_oidc:
                    redirect_uris = (
                        preflight_oidc.rewrite_openshift_oauth_redirect_uris(
                            redirect_uris, preflight
                        )
                    )
                # Confidential OIDC defaults: authorization code only (no
                # implicit / direct-grant unless the form explicitly enables them).
                client_entry = {
                    "rhbk_client_name": str(client.get("name") or client_id),
                    "rhbk_redirect_uris": redirect_uris,
                    "rhbk_web_origins": _split(client.get("web_origins")),
                    "rhbk_default_client_scopes": ["groups"],
                    "rhbk_attach_default_client_scopes": True,
                    "rhbk_public_client": bool(client.get("public_client", False)),
                    "rhbk_standard_flow_enabled": bool(
                        client.get("standard_flow_enabled", True)
                    ),
                    "rhbk_implicit_flow_enabled": bool(
                        client.get("implicit_flow_enabled", False)
                    ),
                    "rhbk_direct_access_grants_enabled": bool(
                        client.get("direct_access_grants_enabled", False)
                    ),
                    "rhbk_protocol": str(
                        client.get("protocol") or "openid-connect"
                    ),
                    "rhbk_client_authenticator_type": str(
                        client.get("client_authenticator_type")
                        or "client-secret"
                    ),
                    preflight_oidc.RHBK_CLIENT_ADO_OWNER_KEY: (
                        preflight_oidc.rhbk_client_ado_owner(
                            preflight, selected_components, client_id, client
                        )
                    ),
                }
                if is_openshift_oidc and not client_entry["rhbk_public_client"]:
                    # OpenShift OAuth IdP expects a confidential client secret.
                    client_entry["rhbk_service_accounts_enabled"] = bool(
                        client.get("service_accounts_enabled", False)
                    )
                newly_managed[client_id] = client_entry
            drop_ids = preflight_oidc.rhbk_clients_force_drop_ids(
                preflight, selected_components, clients
            )
            rhbk_clients = preflight_oidc.merge_rhbk_clients_for_regen(
                prior_rhbk_clients, newly_managed, drop_ids
            )
            if rhbk_clients:
                vars_data["rhbk_clients"] = rhbk_clients
                vars_data["components_env"]["rhbk"]["rhbk_clients"] = copy.deepcopy(
                    rhbk_clients)
                vars_data_changed = True
            else:
                # Nothing left to provision: clear a prior run's list so Deploy
                # RHBK Client cannot recreate dropped ADO-owned clients.
                if vars_data.pop("rhbk_clients", None) is not None:
                    vars_data_changed = True
                env_rhbk = (vars_data.get("components_env") or {}).get("rhbk")
                if isinstance(env_rhbk, dict) and env_rhbk.pop(
                    "rhbk_clients", None
                ) is not None:
                    vars_data_changed = True
            legacy_client = str(public_values.get("client") or "").strip()
            if legacy_client:
                matching_row = next(
                    (
                        row
                        for row in (clients if isinstance(clients, list) else [])
                        if isinstance(row, dict)
                        and str(row.get("id") or row.get("client_id") or "").strip()
                        == legacy_client
                    ),
                    None,
                )
                if matching_row is not None and not preflight_oidc.rhbk_client_is_managed(
                    matching_row
                ):
                    if vars_data.pop("rhbk_client", None) is not None:
                        vars_data_changed = True
                else:
                    vars_data["rhbk_client"] = legacy_client
            # Never fall back to the first/legacy client or an invented name: that can
            # wire OpenShift OAuth to another app's client (for example Grafana).
            _oidc_client = resolve_openshift_oidc_client_id(public_values)
            if not _oidc_client and openshift_oidc_requested():
                fail_openshift_oidc_client_missing()
            _oidc_idp = str(
                first_present(
                    public_values.get("openshift_oidc_idp_name"),
                    ((preflight.get("openshift") or {}).get("oauth_rhbk") or {}).get(
                        "idp_name"
                    ),
                    "Keycloak",
                )
                or "Keycloak"
            )
            _issuer_host = _rhbk_host or strip_host(vars_data.get("ocp_rhbk_hostname"))
            if _oidc_client:
                _prior_oidc = vars_data.get("openshift_oidc_auth")
                oidc_auth = {
                    "enabled": True,
                    "keycloak_client_id": str(_oidc_client),
                    "openshift_oidc_idp_name": _oidc_idp,
                    "openshift_oidc_mapping_method": (
                        preflight_oidc.resolve_openshift_oidc_mapping_method(
                            preflight,
                            _prior_oidc if isinstance(_prior_oidc, dict) else None,
                        )
                    ),
                    "openshift_oauth_resource_name": "cluster",
                    "extra_scopes": ["groups"],
                    "openshift_oauth_redirect_uri": (
                        preflight_oidc.openshift_oauth_redirect_uri(
                            preflight, _oidc_idp
                        )
                    ),
                }
                if _issuer_host:
                    oidc_auth["issuer"] = f"https://{_issuer_host}/realms/{_realm}"
                if not rhbk_standalone_selected:
                    vars_data["openshift_oidc_client_id"] = str(_oidc_client)
                    vars_data["openshift_oidc_auth"] = oidc_auth
                    vars_data["components_env"]["rhbk"]["openshift_oidc_auth"] = copy.deepcopy(
                        oidc_auth)
                    vars_data_changed = True
            else:
                # No OpenShift client and OpenShift OIDC not requested: drop values a
                # previous run generated for a client that may since have been removed.
                for stale_key in ("openshift_oidc_client_id", "openshift_oidc_auth"):
                    if vars_data.pop(stale_key, None) is not None:
                        vars_data_changed = True
            # Standalone ZIP / hostname / TLS only when option is selected.
            # Do not let UI default standalone_hostname force platform=rhel on OCP.
            if rhbk_standalone_selected:
                standalone_hostname = first_present(public_values.get("standalone_hostname"))
                if standalone_hostname:
                    _standalone_host = str(standalone_hostname)
                    vars_data["rhbk_standalone_hostname"] = _standalone_host
                    vars_data["install_rhbk_standalone_hostname"] = _standalone_host
                    vars_data["rhbk_hostname"] = _standalone_host
                    vars_data["rhbk_host"] = _standalone_host
                    vars_data["install_rhbk_platform"] = "rhel"
                    vars_data["rhbk_platform"] = "rhel"
                    vars_data.setdefault("components_env", {}).setdefault("rhbk", {})
                    vars_data["components_env"]["rhbk"]["rhbk_hostname"] = _standalone_host
                    vars_data["components_env"]["rhbk"]["rhbk_host"] = _standalone_host
                    vars_data["components_env"]["rhbk"]["install_rhbk_platform"] = "rhel"
                    vars_data["components_env"]["rhbk"]["rhbk_platform"] = "rhel"
                    vars_data_changed = True
                zip_url = first_present(public_values.get("standalone_zip_url"))
                zip_filename = first_present(
                    public_values.get("standalone_zip_file"),
                    Path(str(public_values.get("standalone_zip") or "")).name
                    if public_values.get("standalone_zip")
                    else None,
                )
                zip_upload = first_present(public_values.get("standalone_zip_upload_path"))
                zip_content = first_present(secret_values.get("standalone_zip_content_base64"))
                zip_git_repo = first_present(public_values.get("standalone_zip_git_repo"))
                zip_git_path = first_present(public_values.get("standalone_zip_git_path"))
                zip_git_branch = first_present(public_values.get("standalone_zip_git_branch"))
                zip_source = str(
                    first_present(public_values.get("standalone_zip_source")) or ""
                ).strip().lower()
                if zip_source not in ("url", "git", "upload"):
                    if zip_git_repo:
                        zip_source = "git"
                    elif zip_url:
                        zip_source = "url"
                    elif zip_content or zip_upload or zip_filename:
                        zip_source = "upload"
                    else:
                        zip_source = ""
                if zip_source:
                    vars_data["rhbk_standalone_zip_source"] = zip_source
                    vars_data["install_rhbk_standalone_zip_source"] = zip_source
                    vars_data_changed = True
                if zip_source in ("", "url") and zip_url:
                    vars_data["rhbk_standalone_zip_url"] = str(zip_url)
                    vars_data_changed = True
                if zip_source == "git":
                    if zip_git_repo:
                        vars_data["rhbk_standalone_zip_git_repo"] = str(zip_git_repo)
                        vars_data["install_rhbk_standalone_zip_git_repo"] = str(zip_git_repo)
                        vars_data_changed = True
                    if zip_git_path:
                        vars_data["rhbk_standalone_zip_git_path"] = str(zip_git_path)
                        vars_data["install_rhbk_standalone_zip_git_path"] = str(zip_git_path)
                        vars_data_changed = True
                    if zip_git_branch:
                        vars_data["rhbk_standalone_zip_git_branch"] = str(zip_git_branch)
                        vars_data["install_rhbk_standalone_zip_git_branch"] = str(
                            zip_git_branch
                        )
                        vars_data_changed = True
                if zip_source in ("", "upload"):
                    if zip_content:
                        zip_target = write_repo_file_from_preflight(
                            zip_filename,
                            zip_content,
                            "rhbk.zip",
                            "base64",
                        )
                        vars_data["rhbk_standalone_zip"] = QuotedString(
                            playbook_file_ref(zip_target.name)
                        )
                        vars_data_changed = True
                    elif zip_upload and Path(str(zip_upload)).is_file():
                        zip_target = copy_repo_file_from_path(
                            zip_upload,
                            zip_filename,
                            "rhbk.zip",
                        )
                        vars_data["rhbk_standalone_zip"] = QuotedString(
                            playbook_file_ref(zip_target.name)
                        )
                        vars_data_changed = True
                    elif zip_filename and str(zip_filename).lower().endswith(".zip"):
                        typed_zip = str(public_values.get("standalone_zip") or "")
                        if typed_zip.startswith("/"):
                            vars_data["rhbk_standalone_zip"] = typed_zip
                        else:
                            vars_data["rhbk_standalone_zip"] = QuotedString(
                                playbook_file_ref(Path(str(zip_filename)).name)
                            )
                        vars_data_changed = True
                if public_values.get("standalone_admin_user"):
                    vars_data["rhbk_admin_user"] = str(public_values.get("standalone_admin_user"))
                if secret_values.get("standalone_admin_password"):
                    vars_data["rhbk_admin_password"] = vault_ref("vault_rhbk_admin_password")
                    vault_data["vault_rhbk_admin_password"] = QuotedString(
                        str(secret_values.get("standalone_admin_password"))
                    )
                    vault_data_changed = True
                tls_crt = first_present(
                    secret_values.get("standalone_tls_crt"),
                    public_values.get("standalone_tls_crt"),
                )
                tls_key = first_present(secret_values.get("standalone_tls_key"))
                if tls_crt:
                    vars_data["rhbk_standalone_tls_crt"] = vault_ref(
                        "vault_rhbk_standalone_tls_crt")
                    vars_data["tls_crt"] = vault_ref("vault_rhbk_standalone_tls_crt")
                    vault_data["vault_rhbk_standalone_tls_crt"] = QuotedString(str(tls_crt))
                    vault_data_changed = True
                if tls_key:
                    vars_data["rhbk_standalone_tls_key"] = vault_ref(
                        "vault_rhbk_standalone_tls_key")
                    vars_data["tls_key"] = vault_ref("vault_rhbk_standalone_tls_key")
                    vault_data["vault_rhbk_standalone_tls_key"] = QuotedString(str(tls_key))
                    vault_data_changed = True
                if tls_crt and tls_key:
                    vars_data["rhbk_standalone_https_enabled"] = True
                    vars_data["install_rhbk_standalone_https_enabled"] = True
            for mapper_key in (
                "group_mapper_name",
                "group_mapper_claim",
                "group_mapper_group_path",
                "group_mapper_sync_mode",
                "group_mapper_groups_dn",
                "group_mapper_membership_attribute",
                "group_mapper_membership_attribute_type",
                "group_mapper_group_name_attribute",
                "group_mapper_group_object_classes",
                "group_mapper_preserve_inheritance",
                "group_mapper_ignore_missing_groups",
                "federation_name",
                "federation_provider",
                "federation_ldap_url",
                "federation_bind_dn",
                "federation_users_dn",
            ):
                if public_values.get(mapper_key) is not None:
                    vars_data[mapper_key] = public_values.get(mapper_key)
                    if mapper_key == "federation_name":
                        vars_data["rhbk_federation_name"] = str(public_values.get(mapper_key))
            scope_name = first_present(public_values.get("client_scope_name"))
            if scope_name is not None:
                normalized_scope = str(scope_name).strip()
                if normalized_scope.lower() in ("group", ""):
                    normalized_scope = "groups"
                vars_data["client_scope_name"] = normalized_scope
                vars_data["rhbk_client_scope_name"] = normalized_scope
            elif "client_scopes" in (preflight.get("component_options") or {}).get("rhbk", []):
                vars_data["client_scope_name"] = "groups"
                vars_data["rhbk_client_scope_name"] = "groups"
            scope_protocol = first_present(
                public_values.get("client_scope_protocol"),
                public_values.get("rhbk_client_scope_protocol"),
            )
            if scope_protocol is not None and str(scope_protocol).strip():
                vars_data["rhbk_client_scope_protocol"] = str(scope_protocol).strip()
            elif "client_scopes" in (preflight.get("component_options") or {}).get("rhbk", []):
                vars_data["rhbk_client_scope_protocol"] = "openid-connect"
            scope_mapper_name = first_present(
                public_values.get("client_scope_mapper_name"),
                public_values.get("rhbk_client_mapper_name"),
            )
            if scope_mapper_name is not None and str(scope_mapper_name).strip():
                vars_data["rhbk_client_mapper_name"] = str(scope_mapper_name).strip()
            scope_mapper_claim = first_present(
                public_values.get("client_scope_mapper_claim"),
                public_values.get("group_mapper_claim"),
            )
            if scope_mapper_claim is not None and str(scope_mapper_claim).strip():
                vars_data["rhbk_client_mapper_claim"] = str(scope_mapper_claim).strip()
            scope_mapper_type = first_present(
                public_values.get("client_scope_mapper_claim_type"),
                public_values.get("rhbk_client_mapper_claim_type"),
            )
            if scope_mapper_type is not None and str(scope_mapper_type).strip():
                vars_data["rhbk_client_mapper_claim_type"] = str(scope_mapper_type).strip()
            # Build Keycloak ldap_config for rhbk_manage_federation.
            # Authorization is explicit Step 4 Federation only — never infer from
            # populated federation_* fields, vault seeds, or collection defaults.
            # Empty form strings must never wipe connectionUrl / bindDn when
            # Federation *is* selected (that left Keycloak with blank Connection
            # URL / Bind DN while bindCredential stayed set).
            rhbk_opts = [str(x) for x in ((preflight.get("component_options") or {}).get("rhbk") or [])]
            federation_selected = "federation" in rhbk_opts
            if federation_selected:
                existing_ldap = vault_data.get("ldap_config")
                if not isinstance(existing_ldap, dict):
                    existing_ldap = vars_data.get("ldap_config")
                if not isinstance(existing_ldap, dict):
                    existing_ldap = {}
                built_ldap = rhbk_ldap_federation.build_rhbk_ldap_config(
                    public=public_values,
                    secret=secret_values,
                    existing=existing_ldap,
                    apply_freeipa_defaults=True,
                )
                if rhbk_ldap_federation.merge_ldap_config_into_vault(vault_data, built_ldap):
                    vault_data_changed = True
                existing_user_mappers = vault_data.get("ldap_user_mappers")
                if not isinstance(existing_user_mappers, list):
                    existing_user_mappers = []
                generated_user_mappers = rhbk_ldap_federation.generated_ldap_user_mappers(
                    built_ldap,
                    existing_user_mappers,
                )
                if generated_user_mappers != existing_user_mappers:
                    vault_data["ldap_user_mappers"] = generated_user_mappers
                    vault_data_changed = True
                vars_data["ldap_user_mapper_names"] = [
                    str(item.get("name"))
                    for item in generated_user_mappers
                    if isinstance(item, dict) and item.get("name")
                ]
                vars_data_changed = True
                verify_sync = public_values.get("federation_verify_sync")
                vars_data["rhbk_federation_verify_sync"] = bool(
                    verify_sync is True
                    or str(verify_sync or "").strip().lower() in {"1", "true", "yes", "on"}
                )
                vars_data_changed = True
                # Keep bindCredential only in vault. Non-secret keys in vars help
                # operators inspect Connection URL / Bind DN without opening vault.
                public_ldap = {
                    key: value
                    for key, value in built_ldap.items()
                    if key != "bindCredential" and str(value or "").strip()
                }
                if public_ldap:
                    vars_data["ldap_config_public"] = public_ldap
                    vars_data_changed = True
                group_cfg = vars_data.get("ldap_group_config")
                if not isinstance(group_cfg, dict) or not group_cfg:
                    defaults = rhbk_ldap_federation.build_ldap_group_mapper_config(
                        public=public_values,
                        existing={},
                        users_dn=str(built_ldap.get("usersDn") or ""),
                    )
                    if defaults.get("groups.dn"):
                        vars_data["ldap_group_config"] = defaults
                        vars_data_changed = True
            fed_name = first_present(public_values.get("federation_name"))
            if fed_name is not None and str(fed_name).strip():
                vault_data["rhbk_federation_name"] = str(fed_name).strip()
                vars_data["rhbk_federation_name"] = str(fed_name).strip()
                vars_data["federation_name"] = str(fed_name).strip()
                vault_data_changed = True
                vars_data_changed = True
            elif "federation" in [str(x) for x in rhbk_opts]:
                default_fed = "LDAP"
                vars_data["federation_name"] = default_fed
                vars_data["rhbk_federation_name"] = default_fed
                vault_data["rhbk_federation_name"] = default_fed
                vault_data_changed = True
                vars_data_changed = True

            # LDAP Group Mapping can run against an existing provider. Build
            # ldap_group_config from the form even when Federation is not selected.
            if "group_mapper" in [str(x) for x in rhbk_opts]:
                existing_group = vars_data.get("ldap_group_config")
                if not isinstance(existing_group, dict):
                    existing_group = {}
                users_dn = str(
                    first_present(
                        public_values.get("federation_users_dn"),
                        (vault_data.get("ldap_config") or {}).get("usersDn")
                        if isinstance(vault_data.get("ldap_config"), dict)
                        else None,
                        "",
                    )
                    or ""
                )
                vars_data["ldap_group_config"] = (
                    rhbk_ldap_federation.build_ldap_group_mapper_config(
                        public=public_values,
                        existing=existing_group,
                        users_dn=users_dn,
                    )
                )
                vars_data_changed = True

            if "idp" in [str(x) for x in rhbk_opts]:
                idp_alias = first_present(
                    public_values.get("idp_alias"),
                    public_values.get("entra_idp_alias"),
                    public_values.get("idp_name"),
                )
                if idp_alias is not None and str(idp_alias).strip():
                    vars_data["entra_idp_alias"] = str(idp_alias).strip()
                    vars_data_changed = True
                idp_client_id = first_present(
                    public_values.get("idp_client_id"),
                    public_values.get("entra_client_id"),
                )
                if idp_client_id is not None and str(idp_client_id).strip():
                    vars_data["entra_client_id"] = str(idp_client_id).strip()
                    vars_data_changed = True
                discovery = str(
                    first_present(
                        public_values.get("idp_discovery_url"),
                        public_values.get("rhbk_setup_idp_entra_discovery_url"),
                    )
                    or ""
                ).strip()
                if discovery:
                    discovery = discovery.rstrip("/")
                    suffix = "/.well-known/openid-configuration"
                    if discovery.lower().endswith(suffix):
                        discovery = discovery[: -len(suffix)]
                    vars_data["rhbk_setup_idp_entra_discovery_url"] = discovery
                    vars_data_changed = True
                idp_secret = first_present(secret_values.get("idp_client_secret"))
                if idp_secret is not None and str(idp_secret).strip():
                    vault_data["entra_client_secret"] = QuotedString(str(idp_secret))
                    vars_data["entra_client_secret"] = vault_ref("entra_client_secret")
                    vault_data_changed = True
                    vars_data_changed = True

            if "client_mappers" in [str(x) for x in rhbk_opts]:
                raw_mappers = public_values.get("application_token_mappers")
                mapper_rows = raw_mappers if isinstance(raw_mappers, list) else []
                normalized_mappers = []
                for row in mapper_rows:
                    if not isinstance(row, dict):
                        continue
                    client_id = str(row.get("client_id") or "").strip()
                    name = str(row.get("name") or "").strip()
                    mapper_type = str(
                        row.get("mapper_type") or row.get("protocolMapper") or ""
                    ).strip()
                    if not client_id or not name or not mapper_type:
                        continue
                    normalized_mappers.append(
                        {
                            "client_id": client_id,
                            "name": name,
                            "mapper_type": mapper_type,
                            "protocolMapper": mapper_type,
                            "claim": str(row.get("claim") or name).strip(),
                            "claim_type": str(row.get("claim_type") or "String").strip(),
                            "user_attribute": str(row.get("user_attribute") or "").strip(),
                            "claim_value": str(row.get("claim_value") or "").strip(),
                            "full_path": bool(row.get("full_path", False)),
                            "protocol": "openid-connect",
                        }
                    )
                if not normalized_mappers:
                    legacy_name = str(public_values.get("client_mapper_name") or "").strip()
                    legacy_client = str(
                        first_present(
                            public_values.get("client_mapper_client_id"),
                            public_values.get("client"),
                        )
                        or ""
                    ).strip()
                    if legacy_name and legacy_client:
                        normalized_mappers.append(
                            {
                                "client_id": legacy_client,
                                "name": legacy_name,
                                "mapper_type": (
                                    "oidc-usermodel-attribute-mapper"
                                    if str(public_values.get("client_mapper_user_attribute") or "").strip()
                                    else "oidc-group-membership-mapper"
                                ),
                                "protocolMapper": (
                                    "oidc-usermodel-attribute-mapper"
                                    if str(public_values.get("client_mapper_user_attribute") or "").strip()
                                    else "oidc-group-membership-mapper"
                                ),
                                "claim": str(public_values.get("client_mapper_claim") or legacy_name).strip(),
                                "claim_type": str(
                                    public_values.get("client_mapper_claim_type") or "String"
                                ).strip(),
                                "user_attribute": str(
                                    public_values.get("client_mapper_user_attribute") or ""
                                ).strip(),
                                "claim_value": "",
                                "full_path": False,
                                "protocol": "openid-connect",
                            }
                        )
                vars_data["rhbk_application_token_mappers"] = normalized_mappers
                vars_data_changed = True

            if not rhbk_standalone_selected:
                purge_standalone_install_vars(vars_data, "rhbk")
                vars_data_changed = True

        if component == "aap":
            preflight_aap = preflight.get("aap") or {}
            pre_installs = preflight.get("pre_installs") or {}
            if not isinstance(pre_installs, dict):
                pre_installs = {}
            pre_aap = pre_installs.get("aap") if isinstance(pre_installs, dict) else {}
            if not isinstance(pre_aap, dict):
                pre_aap = {}
            install_target = str(
                first_present(
                    public_values.get("install_target"),
                    pre_aap.get("install_target"),
                    "openshift",
                )
                or "openshift"
            ).strip().lower()
            if install_target not in ("openshift", "rhel"):
                install_target = "openshift"
            vars_data["install_aap_target"] = install_target
            public_values["install_target"] = install_target
            deployment_version = aap_dotted_version(
                public_values.get("deployment_version"),
                public_values.get("version"),
                preflight_aap.get("version"),
                default="2.7",
            )
            namespace = str(public_values.get("namespace") or "aap")
            instance_name = str(
                public_values.get("instance_name") or namespace
            )
            admin_password_secret = f"{instance_name}-admin-password"
            admin_username = str(
                first_present(
                    public_values.get("admin_username"),
                    preflight_aap.get("admin_username"),
                    "admin",
                )
                or "admin"
            )
            # license_only may not be finalized until later in this block;
            # detect attach early so General-tab password wins.
            _attach_early = (
                isinstance(preflight.get("pre_installs"), dict)
                and as_bool(
                    (preflight.get("pre_installs") or {}).get("attach_aap_license"),
                    False,
                )
                and not as_bool(
                    (preflight.get("pre_installs") or {}).get("install_aap"),
                    False,
                )
            ) or as_bool(public_values.get("license_only"), False)
            if _attach_early:
                admin_password = first_present(
                    preflight_aap.get("admin_password"),
                    secret_values.get("admin_password"),
                )
            else:
                admin_password = first_present(
                    secret_values.get("admin_password"),
                    preflight_aap.get("admin_password"),
                )
            if admin_password is not None:
                vault_data["aap_admin_password"] = admin_password
                vault_data["vault_controller_password"] = admin_password
                vault_data_changed = True
                vars_data["aap_ocp_install_admin_password"] = vault_ref("aap_admin_password")
                vars_data["aap_ocp_install_admin_user"] = admin_username
            if not first_present(
                vault_data.get("aap_admin_password"),
                vars_data.get("aap_ocp_install_admin_password"),
            ):
                fail_missing_password(
                    "aap",
                    "component_config.aap.admin_password or aap.admin_password",
                )
            vault_data["aap_admin_user"] = admin_username
            vault_data_changed = True
            minimal_footprint = as_bool(
                public_values.get("minimal_footprint"),
                False,
            )
            # Explicit install_* wins. Legacy: minimal_footprint alone (no install_hub /
            # install_eda keys) still disables Hub/EDA. New UI always sends install_*.
            install_controller = as_bool(
                public_values.get("install_controller"),
                True,
            )

            def _install_flag(key, default_when_absent=True, legacy_minimal_off=False):
                if key in public_values and public_values.get(key) not in (None, ""):
                    return as_bool(public_values.get(key), default_when_absent)
                if legacy_minimal_off and minimal_footprint:
                    return False
                return default_when_absent

            install_hub = _install_flag("install_hub", True, legacy_minimal_off=True)
            install_eda = _install_flag("install_eda", True, legacy_minimal_off=True)
            install_lightspeed = _install_flag(
                "install_lightspeed", False, legacy_minimal_off=True
            )
            openshift_values = preflight.get("openshift") or {}
            api_host = first_present(
                openshift_values.get("api_host"),
                openshift_values.get("host"),
                preflight.get("api_host"),
            )
            if install_target == "rhel":
                standalone_host = str(
                    first_present(
                        public_values.get("standalone_hostname"),
                        pre_aap.get("standalone_hostname"),
                        public_values.get("hostname"),
                        preflight_aap.get("hostname"),
                    )
                    or ""
                ).strip()
                standalone_db = str(
                    first_present(
                        public_values.get("standalone_database_hostname"),
                        pre_aap.get("standalone_database_hostname"),
                        standalone_host,
                    )
                    or standalone_host
                ).strip()
                vars_data["aap_setup_down_type"] = str(
                    public_values.get("aap_setup_down_type")
                    or pre_aap.get("aap_setup_down_type")
                    or "setup-bundle"
                )
                vars_data["aap_setup_down_version"] = deployment_version
                vars_data["aap_setup_containerized"] = as_bool(
                    first_present(
                        public_values.get("aap_setup_containerized"),
                        pre_aap.get("aap_setup_containerized"),
                    ),
                    True,
                )
                bundle_dir = str(
                    first_present(
                        public_values.get("aap_setup_bundle_dir"),
                        pre_aap.get("aap_setup_bundle_dir"),
                    )
                    or ""
                ).strip()
                bundle_file = str(
                    first_present(
                        public_values.get("aap_setup_bundle_file"),
                        pre_aap.get("aap_setup_bundle_file"),
                    )
                    or ""
                ).strip()
                if bundle_dir:
                    vars_data["aap_setup_down_dest_dir"] = bundle_dir
                    vars_data["aap_setup_working_dir"] = bundle_dir
                    vars_data["aap_setup_prep_working_dir"] = bundle_dir
                if bundle_file:
                    vars_data["aap_setup_prep_installer_file"] = bundle_file
                    vars_data["install_aap_rhel_download"] = False
                ssh_user = str(
                    first_present(
                        public_values.get("aap_setup_ssh_user"),
                        pre_aap.get("aap_setup_ssh_user"),
                    )
                    or ""
                ).strip()
                if standalone_host:
                    vars_data["aap_setup_ssh_host"] = standalone_host
                if ssh_user:
                    vars_data["aap_setup_ssh_user"] = ssh_user
                ssh_password = first_present(
                    secret_values.get("aap_setup_ssh_password"),
                    pre_aap.get("aap_setup_ssh_password"),
                )
                if ssh_password:
                    # Vault only — do not also write vars_data["aap_setup_ssh_password"]
                    # = vault_ref(...): that self-reference wins over vault and loops.
                    vault_data["aap_setup_ssh_password"] = ssh_password
                    vault_data_changed = True
                ssh_key = first_present(
                    secret_values.get("aap_setup_ssh_private_key_secret"),
                    pre_aap.get("aap_setup_ssh_private_key_secret"),
                    public_values.get("aap_setup_ssh_private_key"),
                    pre_aap.get("aap_setup_ssh_private_key"),
                )
                if ssh_key:
                    vault_data["aap_setup_ssh_private_key"] = ssh_key
                    vault_data_changed = True
                if standalone_host:
                    db_host = standalone_db or standalone_host
                    # AAP 2.7 containerized growth topology co-locates gateway,
                    # hub, eda, and metrics with controller on one host.
                    if vars_data.get("aap_setup_containerized"):
                        vars_data["aap_setup_prep_inv_nodes"] = {
                            "automationgateway": {standalone_host: ""},
                            "automationcontroller": {standalone_host: ""},
                            "automationhub": {standalone_host: ""},
                            "automationeda": {standalone_host: ""},
                            "automationmetrics": {standalone_host: ""},
                            "database": {db_host: ""},
                        }
                    else:
                        vars_data["aap_setup_prep_inv_nodes"] = {
                            "automationcontroller": {standalone_host: ""},
                            "database": {db_host: ""},
                        }
                    vars_data["hostname"] = standalone_host
                    vars_data["aap_hostname"] = standalone_host
                    public_values["standalone_hostname"] = standalone_host
                    public_values["hostname"] = standalone_host
                    if standalone_db:
                        public_values["standalone_database_hostname"] = standalone_db
                inv_all = {}
                if admin_password is not None:
                    admin_vault = vault_ref("aap_admin_password")
                    inv_all["admin_password"] = admin_vault
                    # containerized installer inventory + health checks
                    inv_all["controller_admin_password"] = admin_vault
                    inv_all["hub_admin_password"] = admin_vault
                    inv_all["eda_admin_password"] = admin_vault
                    inv_all["gateway_admin_password"] = admin_vault
                    inv_all["pg_password"] = admin_vault
                    inv_all["registry_password"] = admin_vault
                    # Managed DB (database group on the same host) requires these.
                    inv_all["postgresql_admin_username"] = "postgres"
                    inv_all["postgresql_admin_password"] = admin_vault
                    inv_all["gateway_pg_password"] = admin_vault
                    inv_all["controller_pg_password"] = admin_vault
                    inv_all["hub_pg_password"] = admin_vault
                    inv_all["eda_pg_password"] = admin_vault
                    if standalone_db:
                        inv_all["gateway_pg_host"] = standalone_db
                        inv_all["controller_pg_host"] = standalone_db
                        inv_all["hub_pg_host"] = standalone_db
                        inv_all["eda_pg_host"] = standalone_db
                        inv_all["automationmetrics_pg_host"] = standalone_db
                        inv_all["automationmetrics_controller_read_pg_host"] = (
                            standalone_db
                        )
                    inv_all["automationmetrics_pg_password"] = admin_vault
                    inv_all["automationmetrics_controller_read_pg_password"] = (
                        admin_vault
                    )
                if vars_data.get("aap_setup_containerized"):
                    inv_all["bundle_install"] = "true"
                    # Single-node / co-located install — cluster mode needs ≥6 redis hosts.
                    inv_all["redis_mode"] = "standalone"
                    # Nested installer must SSH as non-root (not local+root).
                    # Bootstrap may still use aap_setup_ssh_user=root to reach
                    # the VM; inventory ansible_user is the install user.
                    inv_all["ansible_connection"] = "ssh"
                    inv_all["ansible_host"] = "127.0.0.1"
                    install_user = str(
                        first_present(
                            public_values.get(
                                "aap_setup_containerized_install_user"
                            ),
                            pre_aap.get(
                                "aap_setup_containerized_install_user"
                            ),
                            vars_data.get(
                                "install_aap_containerized_install_user"
                            ),
                            "cloud-user",
                        )
                        or "cloud-user"
                    ).strip()
                    if install_user and install_user != "root":
                        inv_all["ansible_user"] = install_user
                        # Never set ansible_become in inventory — it overrides
                        # play become:false and makes setup report uid 0.
                        inv_all.pop("ansible_become", None)
                        inv_all.pop("ansible_become_method", None)
                        inv_all["ansible_ssh_private_key_file"] = (
                            f"/home/{install_user}/.ssh/id_ed25519"
                        )
                        inv_all["ansible_ssh_common_args"] = (
                            "-o StrictHostKeyChecking=no "
                            "-o UserKnownHostsFile=/dev/null"
                        )
                        vars_data[
                            "install_aap_containerized_install_user"
                        ] = install_user
                        vars_data[
                            "aap_setup_containerized_install_user"
                        ] = install_user

                    # containerized_installer preflight requires bundle_dir when
                    # bundle_install=true (path must end with /bundle).
                    work = (
                        bundle_dir
                        or vars_data.get("aap_setup_prep_working_dir")
                        or "/var/tmp"
                    ).rstrip("/")
                    extract_name = ""
                    if bundle_file:
                        extract_name = os.path.basename(bundle_file)
                        for _suf in (".tar.gz", ".tgz", ".tar"):
                            if extract_name.endswith(_suf):
                                extract_name = extract_name[: -len(_suf)]
                                break
                    if work.endswith("/bundle"):
                        inv_all["bundle_dir"] = work
                    elif extract_name and work.endswith(extract_name):
                        inv_all["bundle_dir"] = f"{work}/bundle"
                    elif extract_name:
                        inv_all["bundle_dir"] = f"{work}/{extract_name}/bundle"
                    else:
                        inv_all["bundle_dir"] = f"{work}/bundle"
                for src_key, inv_key in (
                    ("aap_gateway_cert_path", "gateway_tls_cert"),
                    ("aap_gateway_key_path", "gateway_tls_key"),
                    ("aap_setup_custom_ca_path", "custom_ca_cert"),
                ):
                    inv_value = str(
                        first_present(
                            public_values.get(src_key),
                            pre_aap.get(src_key),
                        )
                        or ""
                    ).strip()
                    if inv_value:
                        inv_all[inv_key] = inv_value
                if inv_all:
                    vars_data["aap_setup_prep_inv_vars"] = {"all": inv_all}
                # Stamp redis_mode / local connection / non-root user even when
                # inv_all was merged/hot-patched without them.
                if vars_data.get("aap_setup_containerized"):
                    _prep_inv = vars_data.setdefault("aap_setup_prep_inv_vars", {})
                    _prep_all = _prep_inv.setdefault("all", {})
                    _prep_all["redis_mode"] = "standalone"
                    _prep_all["ansible_connection"] = "ssh"
                    _prep_all["ansible_host"] = "127.0.0.1"
                    _inst_user = str(
                        vars_data.get("install_aap_containerized_install_user")
                        or vars_data.get("aap_setup_containerized_install_user")
                        or "cloud-user"
                    ).strip()
                    if _inst_user and _inst_user != "root":
                        _prep_all["ansible_user"] = _inst_user
                        _prep_all.pop("ansible_become", None)
                        _prep_all.pop("ansible_become_method", None)
                        _prep_all["ansible_ssh_private_key_file"] = (
                            f"/home/{_inst_user}/.ssh/id_ed25519"
                        )
                        _prep_all["ansible_ssh_common_args"] = (
                            "-o StrictHostKeyChecking=no "
                            "-o UserKnownHostsFile=/dev/null"
                        )
                        vars_data[
                            "install_aap_containerized_install_user"
                        ] = _inst_user

                # Greenfield: URI health checks fail with no .status before
                # anything listens; aap_utilities then crashes on .status.
                # Force runs setup.sh instead of relying on those checks.
                vars_data["aap_setup_inst_force"] = True
            skip_tls_verify = as_bool(
                openshift_values.get("skip_tls_verify"),
                True,
            )
            if install_target != "rhel":
                if openshift_values.get("token") is not None:
                    vault_data["token"] = openshift_values["token"]
                    vault_data_changed = True
                vars_data["aap_ocp_install_namespace"] = namespace
                vars_data["aap_ocp_install_create_namespace"] = as_bool(
                    public_values.get("create_namespace"),
                    True,
                )
                vars_data["aap_ocp_install_connection"] = {
                    "host": str(api_host or ""),
                    "api_key": vault_ref("token"),
                    "validate_certs": not skip_tls_verify,
                }
                operator_scope_raw = str(
                    public_values.get("operator_scope") or "all_namespaces"
                ).strip().lower().replace("-", "_")
                if operator_scope_raw in (
                    "namespaced",
                    "namespace",
                    "single_namespace",
                ):
                    operator_scope = "namespaced"
                    default_operator_channel = f"stable-{deployment_version}"
                else:
                    operator_scope = "all_namespaces"
                    default_operator_channel = (
                        f"stable-{deployment_version}-cluster-scoped"
                    )
                operator_channel = str(
                    public_values.get("operator_channel")
                    or default_operator_channel
                )
                vars_data["aap_operator_scope"] = operator_scope
                vars_data.setdefault("component_config", {}).setdefault("aap", {})
                vars_data["component_config"]["aap"]["operator_scope"] = (
                    operator_scope
                )
                vars_data["component_config"]["aap"]["operator_channel"] = (
                    operator_channel
                )
                vars_data["aap_ocp_install_operator"] = {
                    "channel": operator_channel,
                    "approval": str(
                        public_values.get("operator_approval") or "automatic"
                    ),
                }
                platform_overrides = normalize_platform_manifest_overrides_for_aap_utilities(
                    public_values.get("platform_manifest_overrides") or {}
                )
                # Managed/external PostgreSQL → AnsibleAutomationPlatform
                # spec.database.* via platform_manifest_overrides.spec.database.
                # infra.aap_utilities 3.5.0 merges overrides at the CR document root,
                # so database MUST be nested under overrides.spec (not overrides.database).
                # Independent of Hub file/S3 storage (file_storage_storage_class).
                db_type = str(
                    public_values.get("database_type") or "managed"
                ).strip().lower()
                spec_overrides = (
                    platform_overrides.get("spec")
                    if isinstance(platform_overrides.get("spec"), dict)
                    else {}
                )
                existing_db = (
                    spec_overrides.get("database")
                    if isinstance(spec_overrides.get("database"), dict)
                    else {}
                )
                db_override = copy.deepcopy(existing_db) if existing_db else {}
                if db_type in ("external", "external_postgres"):
                    db_secret = str(
                        first_present(
                            public_values.get("database_secret"),
                            secret_values.get("database_secret"),
                        )
                        or ""
                    ).strip()
                    if db_secret:
                        db_override["database_secret"] = db_secret
                else:
                    # Optional override → General storage → leave unset (no invented default).
                    pg_sc = str(
                        first_present(
                            public_values.get("postgres_storage"),
                            public_values.get("postgres_storage_class"),
                        )
                        or ""
                    ).strip()
                    if not pg_sc:
                        pg_sc = str(public_values.get("storage") or "").strip()
                    if pg_sc:
                        db_override["postgres_storage_class"] = pg_sc
                    pg_size = str(
                        public_values.get("postgres_storage_size") or "20Gi"
                    ).strip() or "20Gi"
                    storage_req = (
                        db_override.get("storage_requirements")
                        if isinstance(
                            db_override.get("storage_requirements"), dict
                        )
                        else {}
                    )
                    storage_req = copy.deepcopy(storage_req) if storage_req else {}
                    reqs = (
                        storage_req.get("requests")
                        if isinstance(storage_req.get("requests"), dict)
                        else {}
                    )
                    reqs = dict(reqs)
                    reqs["storage"] = pg_size
                    storage_req["requests"] = reqs
                    db_override["storage_requirements"] = storage_req
                    req_cpu = str(
                        public_values.get("postgres_requests_cpu") or ""
                    ).strip()
                    req_mem = str(
                        public_values.get("postgres_requests_memory") or ""
                    ).strip()
                    lim_cpu = str(
                        public_values.get("postgres_limits_cpu") or ""
                    ).strip()
                    lim_mem = str(
                        public_values.get("postgres_limits_memory") or ""
                    ).strip()
                    if req_cpu or req_mem or lim_cpu or lim_mem:
                        rr = (
                            db_override.get("resource_requirements")
                            if isinstance(
                                db_override.get("resource_requirements"), dict
                            )
                            else {}
                        )
                        rr = copy.deepcopy(rr) if rr else {}
                        if req_cpu or req_mem:
                            rreq = (
                                rr.get("requests")
                                if isinstance(rr.get("requests"), dict)
                                else {}
                            )
                            rreq = dict(rreq)
                            if req_cpu:
                                rreq["cpu"] = req_cpu
                            if req_mem:
                                rreq["memory"] = req_mem
                            rr["requests"] = rreq
                        if lim_cpu or lim_mem:
                            rlim = (
                                rr.get("limits")
                                if isinstance(rr.get("limits"), dict)
                                else {}
                            )
                            rlim = dict(rlim)
                            if lim_cpu:
                                rlim["cpu"] = lim_cpu
                            if lim_mem:
                                rlim["memory"] = lim_mem
                            rr["limits"] = rlim
                        db_override["resource_requirements"] = rr
                if db_override:
                    if not isinstance(platform_overrides.get("spec"), dict):
                        platform_overrides["spec"] = {}
                    platform_overrides["spec"]["database"] = db_override
                # Never leave a root-level database key for aap_utilities to mis-merge.
                platform_overrides.pop("database", None)
                vars_data["aap_ocp_install_platform"] = {
                    "instance_name": instance_name,
                    "namespace": namespace,
                    "component_deployment": str(
                        public_values.get("component_deployment") or "unified"
                    ),
                    "admin_user": admin_username,
                    "admin_password_secret": admin_password_secret,
                    "platform_manifest_overrides": platform_overrides,
                }
                try:
                    controller_replicas = int(
                        public_values.get("controller_replicas")
                        or public_values.get("replicas")
                        or 1
                    )
                except (TypeError, ValueError):
                    controller_replicas = 1
                if controller_replicas < 1:
                    controller_replicas = 1
                # Thin Minimal Footprint profile (supported aap_ocp_install keys only).
                # Does not disable components and does not invent CPU/memory requests.
                if minimal_footprint:
                    controller_replicas = 1
                controller_cfg = {
                    "instance_name": f"{instance_name}-controller",
                    "namespace": namespace,
                    "install": install_controller,
                    "admin_user": admin_username,
                    "replicas": controller_replicas,
                    "create_preload_data": (
                        False
                        if minimal_footprint
                        else as_bool(
                            public_values.get("create_preload_data"), True
                        )
                    ),
                    "controller_manifest_overrides": copy.deepcopy(
                        public_values.get("controller_manifest_overrides") or {}
                    ),
                }
                projects_persistence = as_bool(
                    public_values.get("controller_projects_persistence"), False
                )
                if minimal_footprint and not projects_persistence:
                    controller_cfg["projects_persistence"] = False
                elif projects_persistence:
                    controller_cfg["projects_persistence"] = True
                    controller_cfg["projects_storage_size"] = str(
                        public_values.get("controller_projects_storage_size")
                        or "8Gi"
                    )
                vars_data["aap_ocp_install_controller"] = controller_cfg
                # Hub file StorageClass: explicit hub_storage_class when override
                # is on; otherwise inherit General component_config.aap.storage.
                default_storage = str(
                    first_present(
                        public_values.get("storage"),
                        "nfs-csi",
                    )
                    or "nfs-csi"
                ).strip()
                hub_override = as_bool(
                    public_values.get("hub_storage_override"), False
                )
                hub_storage_class = str(
                    public_values.get("hub_storage_class") or ""
                ).strip()
                if hub_override and hub_storage_class:
                    effective_hub_sc = hub_storage_class
                else:
                    effective_hub_sc = default_storage
                vars_data["aap_ocp_install_hub"] = {
                    "instance_name": f"{instance_name}-hub",
                    "namespace": namespace,
                    "install": install_hub,
                    "storage_type": str(
                        public_values.get("hub_storage_type") or "file"
                    ),
                    "file_storage_storage_class": effective_hub_sc,
                    "file_storage_size": str(
                        public_values.get("hub_storage_size") or "20Gi"
                    ),
                    "object_storage_s3_secret": str(
                        public_values.get("hub_s3_secret") or ""
                    ),
                    "object_storage_azure_secret": str(
                        public_values.get("hub_azure_secret") or ""
                    ),
                    "hub_manifest_overrides": copy.deepcopy(
                        public_values.get("hub_manifest_overrides") or {}
                    ),
                }
                eda_cfg = {
                    "instance_name": f"{instance_name}-eda",
                    "namespace": namespace,
                    "install": install_eda,
                    "eda_manifest_overrides": copy.deepcopy(
                        public_values.get("eda_manifest_overrides") or {}
                    ),
                }
                eda_replicas = public_values.get("eda_replicas")
                if eda_replicas not in (None, ""):
                    try:
                        eda_cfg["replicas"] = int(eda_replicas)
                    except (TypeError, ValueError):
                        eda_cfg["replicas"] = 1
                elif install_eda:
                    eda_cfg["replicas"] = 1
                if minimal_footprint and install_eda:
                    eda_cfg["replicas"] = 1
                vars_data["aap_ocp_install_eda"] = eda_cfg
                if minimal_footprint:
                    vars_data["aap_minimal_footprint_profile"] = (
                        "thin-replicas-preload"
                    )
                    vars_data["aap_minimal_footprint_notes"] = (
                        "Applies controller/EDA replicas=1, "
                        "create_preload_data=false, and projects_persistence=false "
                        "unless projects PVC is explicitly enabled. Does not change "
                        "Operator CPU/memory request defaults or disable Hub/EDA."
                    )
                vars_data["aap_ocp_install_lightspeed"] = {
                    "install": install_lightspeed
                }
                vars_data["aap_ocp_install_reset_database"] = as_bool(
                    first_present(
                        public_values.get("reset_database"),
                        pre_installs.get("reset_database"),
                        pre_aap.get("reset_database"),
                    ),
                    False,
                )
            vars_data["aap_minimal_footprint"] = minimal_footprint
            pre_installs = preflight.get("pre_installs") or {}
            if not isinstance(pre_installs, dict):
                pre_installs = {}
            pre_aap = pre_installs.get("aap") if isinstance(pre_installs, dict) else {}
            if not isinstance(pre_aap, dict):
                pre_aap = {}
            # Preflight is SSOT for install/attach — never keep stale group_vars
            # license_only / install_during_bootstrap from a prior attach run.
            want_install = as_bool(pre_installs.get("install_aap"), False)
            want_attach = as_bool(pre_installs.get("attach_aap_license"), False) or as_bool(
                pre_aap.get("license_only"), False
            )
            if want_install:
                vars_data["aap_install_during_bootstrap"] = True
                public_values["install_during_bootstrap"] = True
            elif want_attach:
                vars_data["aap_install_during_bootstrap"] = True
                public_values["install_during_bootstrap"] = True
            else:
                vars_data["aap_install_during_bootstrap"] = False
                public_values["install_during_bootstrap"] = False
            license_mode = str(
                first_present(
                    pre_aap.get("license_mode"),
                    public_values.get("license_mode"),
                    "none",
                )
                or "none"
            ).lower()
            if not want_install and not want_attach:
                license_mode = str(pre_aap.get("license_mode") or "none").lower()
            vars_data["aap_ocp_install_license_mode"] = license_mode
            license_only = bool(want_attach and not want_install)
            vars_data["aap_ocp_install_license_only"] = license_only
            public_values["license_only"] = license_only
            public_values["install_during_bootstrap"] = bool(
                vars_data.get("aap_install_during_bootstrap")
            )
            manifest_file = first_present(
                public_values.get("subscription_manifest_file"),
                pre_aap.get("subscription_manifest_file"),
            )
            if manifest_file:
                vars_data["aap_ocp_install_subscription_manifest_filename"] = str(manifest_file)
            manifest_b64 = first_present(
                public_values.get("subscription_manifest_content_base64"),
                pre_aap.get("subscription_manifest_content_base64"),
                secret_values.get("subscription_manifest_content_base64"),
            )
            if manifest_b64:
                vault_data["aap_ocp_install_subscription_manifest_content_base64"] = manifest_b64
                vault_data_changed = True
            rhn_user = first_present(
                public_values.get("rhn_username"),
                pre_aap.get("rhn_username"),
            )
            rhn_pass = first_present(
                secret_values.get("rhn_password"),
                public_values.get("rhn_password"),
                pre_aap.get("rhn_password"),
            )
            if rhn_user:
                vars_data["aap_ocp_install_rhn_username"] = str(rhn_user)
            if rhn_pass:
                vault_data["aap_ocp_install_rhn_password"] = rhn_pass
                vars_data["aap_ocp_install_rhn_password"] = vault_ref(
                    "aap_ocp_install_rhn_password"
                )
                vault_data_changed = True
            rhn_subscription_id = first_present(
                public_values.get("rhn_subscription_id"),
                pre_aap.get("rhn_subscription_id"),
            )
            if rhn_subscription_id:
                vars_data["aap_ocp_install_rhn_subscription_id"] = str(
                    rhn_subscription_id
                )
            rhn_client_id = first_present(
                public_values.get("rhn_client_id"),
                pre_aap.get("rhn_client_id"),
            )
            rhn_client_secret = first_present(
                secret_values.get("rhn_client_secret"),
                public_values.get("rhn_client_secret"),
                pre_aap.get("rhn_client_secret"),
            )
            if rhn_client_id:
                vars_data["aap_ocp_install_rhn_client_id"] = str(rhn_client_id)
            if rhn_client_secret:
                vault_data["aap_ocp_install_rhn_client_secret"] = rhn_client_secret
                vars_data["aap_ocp_install_rhn_client_secret"] = vault_ref(
                    "aap_ocp_install_rhn_client_secret"
                )
                vault_data_changed = True
            # License-only attach: prefer General tab aap.hostname over stale
            # component_config.aap.hostname (e.g. default aap-aap.apps...).
            if license_only:
                hostname_value = first_present(
                    preflight_aap.get("hostname"),
                    public_values.get("hostname"),
                )
            elif install_target == "rhel":
                hostname_value = first_present(
                    public_values.get("standalone_hostname"),
                    public_values.get("hostname"),
                    preflight_aap.get("hostname"),
                )
            else:
                hostname_value = first_present(
                    public_values.get("hostname"),
                    preflight_aap.get("hostname"),
                )
            if hostname_value:
                host_clean = re.sub(
                    r"^https?://", "", str(hostname_value)
                ).rstrip("/")
                vars_data["hostname"] = host_clean
                vars_data["aap_hostname"] = host_clean
                vars_data["aap_ocp_install_controller_route_host"] = host_clean
            # Manifest base64 must be available to the license task as a var.
            if manifest_b64:
                vars_data[
                    "aap_ocp_install_subscription_manifest_content_base64"
                ] = vault_ref(
                    "aap_ocp_install_subscription_manifest_content_base64"
                )

        if component == "acm":
            for key in (
                "enabled",
                "name",
                "namespace",
                "target_namespace",
                "label_key",
                "label_value",
                "cluster_set",
                "selector_key",
                "selector_value",
                "remediation",
            ):
                source = "policy_" + key
                if source in public_values:
                    vars_data["ocp_acm_policy_" + key] = public_values[source]

            obs_enabled = as_bool(public_values.get("observability_enabled"), False)
            vars_data["ocp_acm_observability_enabled"] = obs_enabled
            vars_data["ocp_acm_policy_enabled"] = as_bool(
                vars_data.get("ocp_acm_policy_enabled"),
                as_bool(public_values.get("policy_enabled"), False),
            )
            if obs_enabled:
                storage_class = first_present(
                    public_values.get("observability_storage_class"),
                    public_values.get("storage"),
                    vars_data.get("storage_class"),
                )
                if storage_class is not None and str(storage_class).strip():
                    vars_data["ocp_acm_observability_storage_class"] = str(
                        storage_class
                    ).strip()
                for src, dest in (
                    ("observability_s3_bucket", "ocp_acm_observability_s3_bucket"),
                    ("observability_s3_endpoint", "ocp_acm_observability_s3_endpoint"),
                ):
                    if public_values.get(src) not in (None, ""):
                        vars_data[dest] = str(public_values.get(src)).strip()
                if "observability_s3_insecure" in public_values:
                    vars_data["ocp_acm_observability_s3_insecure"] = as_bool(
                        public_values.get("observability_s3_insecure"),
                        True,
                    )
                for src, dest in (
                    ("observability_s3_access_key", "ocp_acm_observability_s3_access_key"),
                    ("observability_s3_secret_key", "ocp_acm_observability_s3_secret_key"),
                ):
                    if secret_values.get(src) not in (None, ""):
                        vault_data[dest] = secret_values.get(src)
                        vault_data_changed = True
                        secret_values.pop(src, None)
                    elif public_values.get(src) not in (None, ""):
                        # Allow non-secret path for lab MinIO; still vault preferred.
                        vault_data[dest] = public_values.get(src)
                        vault_data_changed = True
                vars_data_changed = True

        if component == "devspaces":
            for key in ("delivery_mode", "gitops_repo_url", "gitops_revision", "gitops_path",
                        "gitops_namespace", "gitops_project", "gitops_destination"):
                if key in public_values:
                    vars_data["ocp_devspaces_" + key] = public_values[key]
                    if key == "gitops_path" and not public_values[key]:
                        vars_data.pop("ocp_devspaces_gitops_path", None)

            vars_data.setdefault("components_env", {}).setdefault("devspaces", {})
            mapping = {
                "hostname": "hostname",
                "storage": "storage",
                "namespace": "app_namespace",
                "disable_default_samples": "disable_default_samples",
                "customize_workspace": "customize_workspace",
                "default_devfile_url": "default_devfile_url",
                "default_workspace_image": "default_workspace_image",
                "dashboard_image": "dashboard_image",
                "che_image_tag": "che_image_tag",
            }
            for src_key, dest_key in mapping.items():
                if public_values.get(src_key) is not None and public_values.get(src_key) != "":
                    vars_data[dest_key] = public_values.get(src_key)
                    vars_data["components_env"]["devspaces"][dest_key] = public_values.get(src_key)
            host = strip_host(public_values.get("hostname"))
            if host:
                vars_data["hostname"] = host
                vars_data["ocp_devspaces_hostname"] = host
                vars_data["components_env"]["devspaces"]["hostname"] = host
                vars_data_changed = True
            # Role-prefixed aliases
            for role_key in (
                "ocp_devspaces_disable_default_samples",
                "ocp_devspaces_customize_workspace",
                "ocp_devspaces_default_devfile_url",
                "ocp_devspaces_default_workspace_image",
                "ocp_devspaces_dashboard_image",
            ):
                plain = role_key.replace("ocp_devspaces_", "", 1)
                if plain in public_values and public_values.get(plain) not in (None, ""):
                    vars_data[role_key] = public_values.get(plain)
            if "disable_default_samples" in public_values:
                vars_data["ocp_devspaces_disable_default_samples"] = as_bool(
                    public_values.get("disable_default_samples"), True
                )
            if "customize_workspace" in public_values:
                vars_data["ocp_devspaces_customize_workspace"] = as_bool(
                    public_values.get("customize_workspace"), False
                )
            if public_values.get("default_devfile_url"):
                vars_data["ocp_devspaces_default_devfile_url"] = public_values.get(
                    "default_devfile_url")
            if public_values.get("default_workspace_image"):
                vars_data["ocp_devspaces_default_workspace_image"] = public_values.get(
                    "default_workspace_image")
            if public_values.get("dashboard_image"):
                vars_data["ocp_devspaces_dashboard_image"] = public_values.get("dashboard_image")

            # Optional DevWorkspace status metrics exporter (Grafana).
            status_exporter_enabled = as_bool(
                public_values.get("status_exporter_enabled"), False
            )
            vars_data["ocp_devspaces_status_exporter_enabled"] = status_exporter_enabled
            vars_data["components_env"]["devspaces"][
                "status_exporter_enabled"
            ] = status_exporter_enabled
            vars_data["status_exporter_enabled"] = status_exporter_enabled
            if status_exporter_enabled:
                vars_data_changed = True

            # Custom getting-started sample (display name + git URL + icon).
            custom_enabled = as_bool(public_values.get("custom_sample_enabled"), False)
            vars_data["ocp_devspaces_custom_sample_enabled"] = custom_enabled
            vars_data["components_env"]["devspaces"]["custom_sample_enabled"] = custom_enabled
            if custom_enabled:
                display_name = str(
                    public_values.get("custom_sample_display_name") or "ADO"
                ).strip() or "ADO"
                description = str(
                    public_values.get("custom_sample_description")
                    or "ADO default Dev Spaces workspace"
                ).strip()
                tags_raw = public_values.get("custom_sample_tags") or "ado"
                if isinstance(tags_raw, list):
                    tags = [str(t).strip() for t in tags_raw if str(t).strip()]
                else:
                    tags = [
                        t.strip()
                        for t in str(tags_raw).split(",")
                        if t.strip()
                    ] or ["ado"]
                sample_url = str(public_values.get("custom_sample_url") or "").strip()
                # Fall back to default_devfile_url when sample URL blank.
                # Role fills a blank url with this Che host's built-in empty UDI
                # empty.yaml so the sample card still renders (empty url = stock tiles).
                if not sample_url:
                    sample_url = str(
                        public_values.get("default_devfile_url") or ""
                    ).strip()
                icon_source = str(
                    public_values.get("custom_sample_icon_source") or "bundled"
                ).strip().lower()
                icon_b64 = str(
                    public_values.get("custom_sample_icon_base64") or ""
                ).strip()
                icon_media = str(
                    public_values.get("custom_sample_icon_mediatype") or "image/png"
                ).strip() or "image/png"
                sample = {
                    "displayName": display_name,
                    "description": description,
                    "tags": tags,
                    "url": sample_url,
                }
                if icon_source == "upload" and icon_b64:
                    sample["icon"] = {
                        "base64data": icon_b64,
                        "mediatype": icon_media,
                    }
                    vars_data["ocp_devspaces_custom_sample_icon_source"] = "upload"
                else:
                    # Role loads roles/ocp_devspaces/files/ado-sample-icon.png
                    vars_data["ocp_devspaces_custom_sample_icon_source"] = "bundled"
                    sample["icon_source"] = "bundled"
                vars_data["ocp_devspaces_custom_samples"] = [sample]
                vars_data["components_env"]["devspaces"]["custom_samples"] = [sample]
                vars_data_changed = True
            elif isinstance(public_values.get("custom_samples"), list) and public_values.get(
                "custom_samples"
            ):
                vars_data["ocp_devspaces_custom_samples"] = public_values.get("custom_samples")
                vars_data["components_env"]["devspaces"]["custom_samples"] = public_values.get(
                    "custom_samples"
                )
                vars_data_changed = True

        if component == "acs":
            acs_admin_password = first_present(
                secret_values.get("admin_password"),
                public_values.get("admin_password"),
            )
            if acs_admin_password:
                vars_data["acs_admin_password"] = vault_ref("vault_acs_admin_password")
                vault_data["vault_acs_admin_password"] = QuotedString(str(acs_admin_password))
                vault_data["acs_admin_password"] = QuotedString(str(acs_admin_password))
                vault_data_changed = True
                vars_data_changed = True
            elif not first_present(
                vault_data.get("vault_acs_admin_password"),
                vault_data.get("acs_admin_password"),
            ):
                fail_missing_password(
                    "ACS Central",
                    "component_config.acs.admin_password",
                )
            for src_key in (
                "policies_source_type",
                "policies_source",
                "reports_source_type",
                "reports_source",
            ):
                if public_values.get(src_key) is not None:
                    vars_data[f"acs_{src_key}"] = public_values.get(src_key)
            if public_values.get("namespace"):
                vars_data["acs_namespace"] = public_values.get("namespace")
                vars_data["ocp_acs_namespace"] = public_values.get("namespace")
            if public_values.get("storage"):
                if apply_storage_var(
                    vars_data,
                    "acs",
                    preflight,
                    public_values["storage"],
                    vars_data_changed,
                ):
                    vars_data_changed = True
                    vars_data["ocp_acs_storage_class"] = vars_data.get("storage")
                    vars_data.setdefault("components_env", {}).setdefault("acs", {})
                    vars_data["components_env"]["acs"]["storage"] = vars_data.get(
                        "storage"
                    )
            acs_host = first_present(public_values.get("hostname"))
            apps_domain = str(
                ((preflight.get("openshift") or {}).get("apps_domain")) or ""
            ).strip()
            # Prefer apps-domain derivation; do not keep a stale form override.
            if apps_domain:
                acs_host = f"central.{apps_domain}"
            if acs_host:
                host_clean = strip_host(str(acs_host))
                if host_clean:
                    vars_data["ocp_acs_hostname"] = host_clean
                    vars_data.setdefault("components_env", {}).setdefault("acs", {})
                    vars_data["components_env"]["acs"]["hostname"] = host_clean
                    vars_data_changed = True

        if component == "acm":
            if public_values.get("namespace"):
                vars_data["name_space"] = public_values.get("namespace")
            channel = str(
                first_present(
                    public_values.get("channel"),
                    vars_data.get("operator_channel"),
                    "release-2.17",
                )
            ).strip()
            # Catalog no longer ships release-2.14 (ResolutionFailed on OLM).
            if (not channel) or channel in (
                "release-2.14",
                "release-2.13",
                "release-2.12",
                "release-2.11",
            ):
                channel = "release-2.17"
            vars_data["operator_channel"] = channel
            vars_data.setdefault("component_config", {}).setdefault("acm", {})
            vars_data["component_config"]["acm"]["channel"] = channel
            vars_data_changed = True
            if public_values.get("storage"):
                vars_data["storage_class"] = public_values.get("storage")

        if component == "mtv":
            channel = first_present(
                public_values.get("channel"),
                vars_data.get("operator_channel"),
            )
            if channel is not None and str(channel).strip():
                vars_data["operator_channel"] = str(channel).strip()
                vars_data_changed = True
            if public_values.get("namespace"):
                vars_data["name_space"] = public_values.get("namespace")
                vars_data_changed = True

        if component == "console":
            def _plugin_names(value):
                if isinstance(value, str):
                    items = [
                        part.strip()
                        for part in value.replace(";", ",").split(",")
                        if part.strip()
                    ]
                elif isinstance(value, list):
                    items = [str(part).strip() for part in value if str(part).strip()]
                else:
                    items = []
                return list(dict.fromkeys(items))

            enable_plugins = _plugin_names(
                first_present(
                    public_values.get("enable_plugins"),
                    public_values.get("ocp_console_plugins_enable"),
                    [],
                )
            )
            disable_plugins = _plugin_names(
                first_present(
                    public_values.get("disable_plugins"),
                    public_values.get("ocp_console_plugins_disable"),
                    [],
                )
            )
            vars_data["ocp_console_plugins_enable"] = enable_plugins
            vars_data["ocp_console_plugins_disable"] = disable_plugins
            vars_data["console_plugins_enable"] = enable_plugins
            vars_data["console_plugins_disable"] = disable_plugins
            vars_data.setdefault("component_config", {}).setdefault("console", {})
            vars_data["component_config"]["console"]["enable_plugins"] = enable_plugins
            vars_data["component_config"]["console"]["disable_plugins"] = disable_plugins
            for stale_key in ("hostname", "storage", "replicas"):
                vars_data.pop(stale_key, None)
                vars_data["component_config"]["console"].pop(stale_key, None)
            vars_data_changed = True

        if component == "openshift_virt":
            openshift_values = preflight.get("openshift") or {}
            openshift_skip_tls = as_bool(
                openshift_values.get("skip_tls_verify"),
                True,
            )
            virt_skip_tls = as_bool(
                first_present(
                    public_values.get("skip_tls_verify"),
                    public_values.get("provision_openshift_virt_skip_tls_verify"),
                ),
                openshift_skip_tls,
            )
            vars_data["provision_openshift_virt_skip_tls_verify"] = virt_skip_tls
            vars_data["skip_tls_verify"] = openshift_skip_tls
            vars_data["verify_ssl"] = not openshift_skip_tls
            vars_data["validate_certs"] = not virt_skip_tls

            api_host = first_present(
                public_values.get("api_host"),
                public_values.get("provision_openshift_virt_api_host"),
                openshift_values.get("api_host"),
                openshift_values.get("host"),
            )
            if api_host is not None:
                vars_data["provision_openshift_virt_api_host"] = str(api_host)

            api_token = first_present(
                secret_values.get("api_token"),
                openshift_values.get("token"),
            )
            if api_token is not None:
                vault_data["provision_openshift_virt_api_token"] = api_token
                vault_data_changed = True
                secret_values.pop("api_token", None)

            if "prefix_length" in public_values:
                try:
                    vars_data["provision_openshift_virt_prefix_length"] = int(
                        public_values.get("prefix_length") or 24
                    )
                except (TypeError, ValueError):
                    vars_data["provision_openshift_virt_prefix_length"] = 24

            if "gateway" in public_values:
                vars_data["provision_openshift_virt_gateway"] = str(
                    public_values.get("gateway") or ""
                )

            if "dns_servers" in public_values:
                dns_servers = public_values.get("dns_servers")
                if isinstance(dns_servers, list):
                    vars_data["provision_openshift_virt_dns_servers"] = [
                        str(item).strip() for item in dns_servers if str(item).strip()
                    ]
                else:
                    vars_data["provision_openshift_virt_dns_servers"] = str(
                        dns_servers or ""
                    )

            if "ip_range" in public_values:
                vars_data["openshift_virt_ip_range"] = str(
                    public_values.get("ip_range") or ""
                )

            # Static IP is chosen at job launch; preflight only seeds shared network defaults.
            vars_data["provision_openshift_virt_static_ip"] = ""
            vars_data["openshift_virt_network_defaults"] = {
                "ip_range": str(
                    vars_data.get("openshift_virt_ip_range")
                    or public_values.get("ip_range")
                    or ""
                ),
                "static_ip": "",
                "prefix_length": int(
                    vars_data.get("provision_openshift_virt_prefix_length") or 24
                ),
                "gateway": str(
                    vars_data.get("provision_openshift_virt_gateway") or ""
                ),
                "dns_servers": vars_data.get(
                    "provision_openshift_virt_dns_servers",
                    "",
                ),
            }

            # Self Service policy: written only when preflight supplies it, so an
            # existing hand-made policy is not removed by a run without one.
            if "self_service" in public_values:
                vars_data["openshift_virt_self_service_policy"] = (
                    normalize_virt_self_service(public_values.get("self_service"))
                )

            virt_short_to_provision = {
                "vm_name": "provision_openshift_virt_vm_name",
                "hostname": "provision_openshift_virt_hostname",
                "namespace": "provision_openshift_virt_namespace",
                "source_kind": "provision_openshift_virt_source_kind",
                "source_name": "provision_openshift_virt_source_name",
                "source_namespace": "provision_openshift_virt_source_namespace",
                "instance_type": "provision_openshift_virt_instance_type",
                "preference": "provision_openshift_virt_preference",
                "cpu_cores": "provision_openshift_virt_cpu_cores",
                "memory": "provision_openshift_virt_memory",
                "storage_class": "provision_openshift_virt_storage_class",
                "root_disk_size": "provision_openshift_virt_root_disk_size",
                "network_mode": "provision_openshift_virt_network_mode",
                "network_name": "provision_openshift_virt_network_name",
                "multus_network_name": "provision_openshift_virt_multus_network_name",
                "cloud_user": "provision_openshift_virt_cloud_user",
                "ssh_public_key": "provision_openshift_virt_ssh_public_key",
                "enable_root_ssh": "provision_openshift_virt_enable_root_ssh",
                "interface_name": "provision_openshift_virt_interface_name",
                "start": "provision_openshift_virt_start",
                "wait_timeout": "provision_openshift_virt_wait_timeout",
                "app_label": "provision_openshift_virt_app_label",
            }
            for source_key, target_key in virt_short_to_provision.items():
                if source_key in public_values and public_values.get(source_key) is not None:
                    vars_data[target_key] = public_values.get(source_key)
                    vars_data_changed = True

            virt_opts = (
                (preflight.get("component_options") or {}).get("openshift_virt")
            )
            if not isinstance(virt_opts, list) or not virt_opts:
                virt_opts = ["single_vm"]
            vars_data["openshift_virt_selected_options"] = [
                str(item).strip() for item in virt_opts if str(item).strip()
            ]
            bulk = public_values.get("bulk") if isinstance(public_values.get("bulk"), dict) else {}
            vars_data["openshift_virt_bulk"] = bulk
            vars_data_changed = True
            passthrough_public_values.pop("bulk", None)

        if component == "ec2_ami_copy":
            ec2_ami_copy_mapping = {
                "source_region": "ec2_ami_copy_source_region",
                "dest_region": "ec2_ami_copy_dest_region",
                "source_image_id": "ec2_ami_copy_source_image_id",
                "name": "ec2_ami_copy_name",
                "description": "ec2_ami_copy_description",
                "kms_key_id": "ec2_ami_copy_kms_key_id",
            }
            for source_key, target_key in ec2_ami_copy_mapping.items():
                if source_key in public_values:
                    vars_data[target_key] = str(public_values.get(source_key) or "")
                    vars_data_changed = True

            for flag_key, target_key in (
                ("wait", "ec2_ami_copy_wait"),
                ("encrypted", "ec2_ami_copy_encrypted"),
                ("copy_image_tags", "ec2_ami_copy_copy_image_tags"),
                ("tag_equality", "ec2_ami_copy_tag_equality"),
            ):
                if flag_key in public_values:
                    vars_data[target_key] = as_bool(public_values.get(flag_key), False)
                    vars_data_changed = True

            if "wait_timeout" in public_values:
                try:
                    vars_data["ec2_ami_copy_wait_timeout"] = int(
                        public_values.get("wait_timeout") or 600
                    )
                except (TypeError, ValueError):
                    vars_data["ec2_ami_copy_wait_timeout"] = 600
                vars_data_changed = True

            if "tags" in public_values and isinstance(public_values.get("tags"), dict):
                vars_data["ec2_ami_copy_tags"] = public_values["tags"]
                vars_data_changed = True

        if component == "ec2_instance":
            ec2_instance_mapping = {
                "name": "ec2_instance_name",
                "image_id": "ec2_instance_image_id",
                "instance_type": "ec2_instance_type",
                "subnet_id": "ec2_instance_subnet_id",
                "key_name": "ec2_instance_key_name",
                "security_group": "ec2_instance_security_group",
                "region": "ec2_instance_region",
                "state": "ec2_instance_state",
            }
            for source_key, target_key in ec2_instance_mapping.items():
                if source_key in public_values:
                    vars_data[target_key] = str(public_values.get(source_key) or "")
                    vars_data_changed = True

            for list_key, target_key in (
                ("security_groups", "ec2_instance_security_groups"),
                ("volumes", "ec2_instance_volumes"),
                ("instance_ids", "ec2_instance_ids"),
                ("include_attributes", "ec2_instance_include_attributes"),
            ):
                if list_key in public_values and isinstance(
                    public_values.get(list_key), list
                ):
                    vars_data[target_key] = public_values[list_key]
                    vars_data_changed = True

            for dict_key, target_key in (
                ("tags", "ec2_instance_tags"),
                ("filters", "ec2_instance_filters"),
            ):
                if dict_key in public_values and isinstance(
                    public_values.get(dict_key), dict
                ):
                    vars_data[target_key] = public_values[dict_key]
                    vars_data_changed = True

            if "assign_public_ip" in public_values:
                vars_data["ec2_instance_assign_public_ip"] = as_bool(
                    public_values.get("assign_public_ip"), False
                )
                vars_data_changed = True

            if "wait" in public_values:
                vars_data["ec2_instance_wait"] = as_bool(
                    public_values.get("wait"), True
                )
                vars_data_changed = True

            if "wait_timeout" in public_values:
                try:
                    vars_data["ec2_instance_wait_timeout"] = int(
                        public_values.get("wait_timeout") or 600
                    )
                except (TypeError, ValueError):
                    vars_data["ec2_instance_wait_timeout"] = 600
                vars_data_changed = True

        if component == "s3_bucket_policy":
            s3_bucket_policy_mapping = {
                "name": "s3_bucket_name",
                "region": "s3_bucket_region",
                "aws_account_id": "s3_bucket_aws_account_id",
                "reader_role_name": "s3_bucket_reader_role_name",
                "policy_file": "s3_bucket_policy_file",
                "endpoint_url": "s3_bucket_endpoint_url",
            }
            for source_key, target_key in s3_bucket_policy_mapping.items():
                if source_key in public_values:
                    vars_data[target_key] = str(public_values.get(source_key) or "")
                    vars_data_changed = True

        if component == "ocp_virtualization":
            # Pin subscription vars into vars_ocp_virtualization.yml so a shared
            # Contoller/inventory operator_channel from ACM (release-2.x) cannot
            # leak into the kubevirt-hyperconverged Subscription / HCO install.
            channel = str(
                first_present(
                    public_values.get("operator_channel"),
                    public_values.get("channel"),
                    "stable",
                )
            ).strip() or "stable"
            # ACM uses release-2.x — never accept that for CNV.
            if channel.startswith("release-"):
                channel = "stable"
            vars_data["operator_channel"] = channel
            vars_data["operator_name"] = str(
                first_present(public_values.get("operator_name"), "kubevirt-hyperconverged")
            )
            vars_data["operator_source"] = str(
                first_present(public_values.get("operator_source"), "redhat-operators")
            )
            vars_data["operator_source_namespace"] = str(
                first_present(
                    public_values.get("operator_source_namespace"),
                    "openshift-marketplace",
                )
            )
            vars_data["name_space"] = str(
                first_present(public_values.get("namespace"), "openshift-cnv")
            )
            vars_data["operator_subscription_namespace"] = vars_data["name_space"]
            vars_data["operatorgroup"] = str(
                first_present(
                    public_values.get("operatorgroup"),
                    "kubevirt-hyperconverged-group",
                )
            )
            vars_data.setdefault("component_config", {}).setdefault(
                "ocp_virtualization", {}
            )
            vars_data["component_config"]["ocp_virtualization"][
                "operator_channel"
            ] = channel
            if "enable_kube_secondary_dns" in public_values:
                vars_data["ocp_virtualization_install_enable_kube_secondary_dns"] = (
                    as_bool(public_values.get("enable_kube_secondary_dns"), False)
                )
            vars_data_changed = True

        if component == "aws":
            if public_values.get("profile") is not None:
                vars_data["aws_profile"] = str(public_values.get("profile") or "")
                vars_data_changed = True
            if public_values.get("default_region") is not None:
                vars_data["aws_default_region"] = str(
                    public_values.get("default_region") or ""
                )
                vars_data_changed = True

        if component == "satellite":
            vars_data.setdefault("components_env", {}).setdefault("satellite", {})
            vars_data["components_env"]["satellite"].pop("storage", None)
            if public_values.get("hostname"):
                satellite_url = str(public_values["hostname"])
                if not satellite_url.startswith(("http://", "https://")):
                    satellite_url = "https://" + satellite_url
                vars_data["components_env"]["satellite"]["hostname"] = public_values["hostname"]
                vars_data["satellite_config_server_url"] = satellite_url
                vars_data["rhel_sat_reg_satellite_host"] = satellite_url
            if public_values.get("organization"):
                vars_data["satellite_config_organization"] = public_values["organization"]
                vars_data["rhel_sat_reg_satellite_org_name"] = public_values["organization"]
            # Prefer non-empty service account; otherwise fall back to Satellite admin
            # so Client Satellite Registration works without Dynamic Inventory filled in.
            sat_api_user = first_present(
                public_values.get("service_account_username"),
                secret_values.get("service_account_username"),
            )
            if sat_api_user is None and first_present(
                secret_values.get("admin_password"),
                public_values.get("admin_password"),
            ):
                sat_api_user = "admin"
            if sat_api_user is not None:
                vars_data["satellite_config_username"] = sat_api_user
                vars_data["satellite_service_account_username"] = sat_api_user
                vars_data["rhel_sat_reg_org_admin_account"] = sat_api_user
                vault_data["vault_satellite_service_account_username"] = sat_api_user
                vault_data_changed = True
            if "validate_certs" in public_values:
                vars_data["satellite_config_validate_certs"] = public_values["validate_certs"]
                vars_data["rhel_sat_reg_validate_certs"] = public_values["validate_certs"]
                vars_data["rhel_sat_reg_insecure"] = not bool(public_values["validate_certs"])
            if public_values.get("deployment_version"):
                vars_data["satellite_config_satellite_deployment_version"] = (
                    public_values["deployment_version"]
                )
                vars_data["satellite_install_deployment_version"] = (
                    public_values["deployment_version"]
                )
            if public_values.get("location"):
                vars_data["satellite_install_location"] = public_values["location"]

            rhn_connected = as_bool(
                first_present(
                    public_values.get("satellite_config_rhn_connected"),
                    public_values.get("rhn_connected"),
                    public_values.get("satellite_install_rhn_connected"),
                ),
                True,
            )
            vars_data["satellite_config_rhn_connected"] = rhn_connected

            manifest_organization = first_present(
                public_values.get("satellite_config_manifest_organization"),
                public_values.get("satellite_install_manifest_organization"),
                public_values.get("satellite_manifest_organization"),
                public_values.get("manifest_organization"),
                public_values.get("organization"),
            )
            if manifest_organization is not None:
                vars_data["satellite_config_organization"] = str(manifest_organization)
                vars_data["rhel_sat_reg_satellite_org_name"] = str(manifest_organization)
            manifest_file = first_present(
                public_values.get("satellite_config_manifest_file"),
                public_values.get("satellite_install_manifest_file"),
                public_values.get("satellite_manifest_file"),
                public_values.get("manifest_file"),
                public_values.get("manifest_filename"),
            )
            manifest_src = first_present(
                public_values.get("satellite_config_manifest_src"),
                public_values.get("satellite_install_manifest_path"),
                public_values.get("satellite_manifest_path"),
                public_values.get("manifest_path"),
            )
            manifest_dest = public_values.get("satellite_config_manifest_path")
            manifest_content = first_present(
                secret_values.get("satellite_manifest_content_base64"),
                secret_values.get("manifest_content_base64"),
                secret_values.get("satellite_manifest_b64"),
                secret_values.get("manifest_b64"),
                secret_values.get("satellite_manifest_content"),
                secret_values.get("manifest_content"),
            )
            if manifest_content is not None:
                manifest_filename = first_present(
                    manifest_file,
                    "satellite-manifest.zip",
                )
                manifest_encoding = first_present(
                    public_values.get("manifest_encoding"),
                    "base64",
                )
                manifest_target = write_repo_file_from_preflight(
                    manifest_filename,
                    manifest_content,
                    "satellite-manifest.zip",
                    manifest_encoding,
                )
                vars_data["satellite_config_manifest_file"] = manifest_target.name
                vars_data["satellite_config_manifest_src"] = QuotedString(
                    playbook_file_ref(manifest_target.name)
                )
                vars_data["satellite_config_manifest_path"] = str(
                    first_present(
                        manifest_dest,
                        "/root/" + manifest_target.name,
                    )
                )
                vars_data["satellite_config_upload_manifest"] = True
            elif manifest_file is not None or manifest_src is not None:
                if manifest_file is not None:
                    manifest_filename = Path(str(manifest_file)).name
                    resolved_src = first_present(
                        manifest_src,
                        playbook_file_ref(manifest_filename),
                    )
                else:
                    manifest_filename = Path(str(manifest_src)).name
                    resolved_src = str(manifest_src)
                vars_data["satellite_config_manifest_file"] = manifest_filename
                if jinja_open in str(resolved_src):
                    vars_data["satellite_config_manifest_src"] = QuotedString(
                        str(resolved_src)
                    )
                else:
                    vars_data["satellite_config_manifest_src"] = str(resolved_src)
                vars_data["satellite_config_manifest_path"] = str(
                    first_present(
                        manifest_dest,
                        "/root/" + manifest_filename,
                    )
                )
                vars_data["satellite_config_upload_manifest"] = True
            for manifest_payload_key in satellite_manifest_payload_keys:
                secret_values.pop(manifest_payload_key, None)
            vg_name = first_present(
                public_values.get("satellite_install_vg_name"),
                public_values.get("satellite_vg_name"),
                public_values.get("vg_name"),
                public_values.get("vgname"),
            )
            if vg_name is not None:
                vars_data["satellite_install_vg_name"] = vg_name
            data_disk_min_size = first_present(
                public_values.get("satellite_install_data_disk_min_size"),
                public_values.get("satellite_data_disk_min_size"),
                public_values.get("data_disk_min_size"),
            )
            if data_disk_min_size is not None:
                vars_data["satellite_install_data_disk_min_size"] = QuotedString(
                    str(data_disk_min_size))
            data_device_name = first_present(
                public_values.get("satellite_install_data_device_name"),
                public_values.get("satellite_data_device_name"),
                public_values.get("data_device_name"),
            )
            if data_device_name is not None:
                vars_data["satellite_install_data_device_name"] = str(data_device_name)
            data_device = first_present(
                public_values.get("satellite_install_data_device"),
                public_values.get("satellite_data_device"),
                public_values.get("data_device"),
            )
            if data_device is not None:
                vars_data["satellite_install_data_device"] = str(data_device)
            rhn_org_id = first_present(
                public_values.get("satellite_install_rhn_org_id"),
                public_values.get("rhn_org_id"),
                public_values.get("org_id"),
                public_values.get("redhat_org_id"),
                public_values.get("satellite_rhn_org_id"),
            )
            if rhn_org_id is not None:
                vault_data["vault_satellite_rhn_org_id"] = QuotedString(str(rhn_org_id))
                vault_data["satellite_install_rhn_org_id"] = QuotedString(str(rhn_org_id))
                vars_data["satellite_install_rhn_org_id"] = vault_ref("vault_satellite_rhn_org_id")
                vars_data["satellite_install_rhn_connected"] = True
                vault_data_changed = True
            rhn_activation_key = first_present(
                public_values.get("satellite_install_rhn_activation_key"),
                public_values.get("admin_rhn_activation_key"),
                public_values.get("satellite_admin_rhn_activation_key"),
                public_values.get("rhn_activation_key"),
                public_values.get("admin_activation_key"),
            )
            if rhn_activation_key is not None:
                vault_data["vault_satellite_rhn_activation_key"] = QuotedString(
                    str(rhn_activation_key))
                vault_data["satellite_install_rhn_activation_key"] = QuotedString(
                    str(rhn_activation_key))
                vars_data["satellite_install_rhn_activation_key"] = vault_ref(
                    "vault_satellite_rhn_activation_key")
                vars_data["satellite_install_rhn_connected"] = True
                vault_data_changed = True
            client_activation_key = first_present(
                public_values.get("activation_key"),
                public_values.get("satellite_activation_key"),
                public_values.get("client_activation_key"),
                public_values.get("rhel_sat_reg_activation_key_name"),
            )
            if client_activation_key is not None:
                vars_data["satellite_activation_key"] = QuotedString(str(client_activation_key))
                vars_data["rhel_sat_reg_activation_key_name"] = QuotedString(
                    str(client_activation_key))
                vars_data_changed = True
            req_dirs = first_present(
                public_values.get("satellite_install_req_dirs"),
                public_values.get("req_dirs"),
            )
            if req_dirs:
                vars_data["satellite_install_req_dirs"] = copy.deepcopy(req_dirs)
            if public_values.get("size"):
                vars_data["satellite_install_size"] = copy.deepcopy(public_values["size"])
            if public_values.get("size_profile"):
                vars_data["satellite_install_size_profile"] = public_values["size_profile"]
                satellite_sizes = vars_data.get("satellite_install_size") or []
                selected_size = next(
                    (
                        item for item in satellite_sizes
                        if isinstance(item, dict)
                        and item.get("name") == public_values["size_profile"]
                    ),
                    {},
                )
                if selected_size.get("min_ram") is not None:
                    vars_data["satellite_install_min_memory_size"] = int(
                        selected_size["min_ram"]) * 1024
                if selected_size.get("min_cpu") is not None:
                    vars_data["satellite_install_min_cpu_count"] = int(selected_size["min_cpu"])

            oidc_cfg = public_values.get("oidc") if isinstance(
                public_values.get("oidc"), dict) else {}
            oidc_client_id = first_present(
                oidc_cfg.get("client_id"),
                public_values.get("oidc_client_id"),
                public_values.get("satellite_oidc_client_id"),
                "ado-satellite",
            )
            issuer_realm = re.search(
                r"/realms/([^/?#]+)",
                str(
                    first_present(
                        oidc_cfg.get("issuer"),
                        public_values.get("oidc_issuer"),
                        public_values.get("satellite_oidc_issuer"),
                    )
                    or ""
                ),
            )
            oidc_realm = first_present(
                oidc_cfg.get("realm"),
                public_values.get("oidc_realm"),
                public_values.get("satellite_oidc_realm"),
                issuer_realm.group(1) if issuer_realm else None,
                ((preflight.get("component_config") or {}).get("rhbk") or {}).get("realm"),
            )
            oidc_keycloak_url = first_present(
                oidc_cfg.get("keycloak_url"),
                public_values.get("keycloak_url"),
                public_values.get("satellite_oidc_keycloak_url"),
            )
            oidc_issuer = first_present(
                oidc_cfg.get("issuer"),
                public_values.get("oidc_issuer"),
                public_values.get("satellite_oidc_issuer"),
            )
            if oidc_issuer is None and oidc_keycloak_url and oidc_realm:
                oidc_issuer = str(oidc_keycloak_url).rstrip("/") + "/realms/" + str(oidc_realm)
            oidc_hostname = str(oidc_keycloak_url or "").strip()
            oidc_hostname = oidc_hostname.replace("https://", "").replace("http://", "")
            oidc_hostname = oidc_hostname.split("/", maxsplit=1)[0]
            if oidc_client_id:
                vars_data["satellite_oidc_client_id"] = str(oidc_client_id)
                vars_data["rhbk_client"] = str(oidc_client_id)
            if oidc_realm:
                vars_data["satellite_oidc_realm"] = str(oidc_realm)
                vars_data["rhbk_realm"] = str(oidc_realm)
            if oidc_keycloak_url:
                vars_data["satellite_oidc_keycloak_url"] = str(oidc_keycloak_url)
            if oidc_hostname:
                vars_data["satellite_oidc_keycloak_hostname"] = oidc_hostname
                vars_data["rhbk_hostname"] = oidc_hostname
            if oidc_issuer:
                vars_data["satellite_oidc_issuer"] = str(oidc_issuer)
            vars_data["satellite_oidc_create_client"] = as_bool(
                first_present(
                    oidc_cfg.get("create_client"),
                    public_values.get("satellite_oidc_create_client"),
                    True,
                ),
                True,
            )
            vars_data["satellite_oidc_keycloak_validate_certs"] = as_bool(
                first_present(
                    oidc_cfg.get("validate_certs"),
                    public_values.get("oidc_validate_certs"),
                    False,
                ),
                False,
            )
            vars_data["rhbk_verify_ssl"] = vars_data["satellite_oidc_keycloak_validate_certs"]
            if vars_data.get("satellite_config_server_url"):
                vars_data["satellite_oidc_server_url"] = vars_data["satellite_config_server_url"]
            vars_data["satellite_oidc_validate_certs"] = vars_data.get(
                "satellite_config_validate_certs", False
            )
            oidc_client_secret = first_present(
                oidc_cfg.get("client_secret"),
                secret_values.get("oidc_client_secret"),
                secret_values.get("client_secret"),
                secret_values.get("satellite_oidc_client_secret"),
            )
            oidc_admin_user = first_present(
                oidc_cfg.get("admin_user"),
                oidc_cfg.get("keycloak_admin_user"),
                public_values.get("keycloak_admin_user"),
                "admin",
            )
            oidc_admin_password = first_present(
                oidc_cfg.get("admin_password"),
                oidc_cfg.get("keycloak_admin_password"),
                secret_values.get("keycloak_admin_password"),
                secret_values.get("rhbk_admin_password"),
                secret_values.get("oidc_admin_password"),
            )
            if oidc_admin_user:
                vars_data["satellite_oidc_admin_user"] = vault_ref("vault_rhbk_admin_user")
                vars_data["rhbk_admin_user"] = vault_ref("vault_rhbk_admin_user")
                vault_data["vault_rhbk_admin_user"] = QuotedString(str(oidc_admin_user))
                vault_data_changed = True
            if oidc_admin_password is not None:
                vars_data["satellite_oidc_admin_password"] = vault_ref("vault_rhbk_admin_password")
                vars_data["rhbk_admin_password"] = vault_ref("vault_rhbk_admin_password")
                vault_data["vault_rhbk_admin_password"] = QuotedString(str(oidc_admin_password))
                vault_data_changed = True
            if oidc_client_secret is not None:
                vars_data["satellite_oidc_client_secret"] = vault_ref(
                    "vault_satellite_oidc_client_secret"
                )
                vault_data["vault_satellite_oidc_client_secret"] = QuotedString(
                    str(oidc_client_secret)
                )
                vault_data_changed = True
            if not satellite_capsule_option_selected(preflight):
                for capsule_key in CAPSULE_INSTALL_VAR_KEYS:
                    if capsule_key in vars_data:
                        vars_data.pop(capsule_key, None)
                        vars_data_changed = True
                    if capsule_key in vault_data:
                        vault_data.pop(capsule_key, None)
                        vault_data_changed = True
                for vault_key in (
                    "vault_capsule_activation_key",
                    "vault_capsule_loadbalancer_activation_key",
                ):
                    if vault_key in vault_data:
                        vault_data.pop(vault_key, None)
                        vault_data_changed = True
            if satellite_capsule_option_selected(preflight):
                capsule_hostname = first_present(
                    public_values.get("capsule_hostname"),
                    public_values.get("capsule_host"),
                )
                if capsule_hostname is not None:
                    vars_data["capsule_hostname"] = str(capsule_hostname)
                    vars_data_changed = True
                if public_values.get("capsule_install_deployment_version") or public_values.get(
                    "capsule_deployment_version"
                ):
                    vars_data["capsule_install_deployment_version"] = str(
                        first_present(
                            public_values.get("capsule_install_deployment_version"),
                            public_values.get("capsule_deployment_version"),
                            public_values.get("deployment_version"),
                        )
                    )
                    vars_data_changed = True
                capsule_location = first_present(
                    public_values.get("capsule_install_location"),
                    public_values.get("capsule_location"),
                    public_values.get("location"),
                )
                if capsule_location is not None:
                    vars_data["capsule_install_location"] = str(capsule_location)
                    vars_data_changed = True
                capsule_org_id = first_present(
                    public_values.get("capsule_install_org_id"),
                    public_values.get("capsule_org_id"),
                    public_values.get("organization"),
                )
                if capsule_org_id is not None:
                    vars_data["capsule_install_org_id"] = str(capsule_org_id)
                    vars_data_changed = True
                capsule_satellite_fqdn = first_present(
                    public_values.get("capsule_install_satellite_fqdn"),
                    public_values.get("capsule_satellite_fqdn"),
                )
                if capsule_satellite_fqdn is not None:
                    vars_data["capsule_install_satellite_fqdn"] = str(capsule_satellite_fqdn)
                    vars_data_changed = True
                capsule_activation_key = first_present(
                    public_values.get("capsule_install_activation_key"),
                    public_values.get("capsule_activation_key"),
                    secret_values.get("capsule_activation_key"),
                    secret_values.get("capsule_install_activation_key"),
                )
                if capsule_activation_key is not None:
                    vault_data["vault_capsule_activation_key"] = QuotedString(
                        str(capsule_activation_key)
                    )
                    vars_data["capsule_install_activation_key"] = vault_ref(
                        "vault_capsule_activation_key"
                    )
                    vault_data_changed = True
                    vars_data_changed = True
                loadbalancer_activation_key = first_present(
                    public_values.get("capsule_install_loadbalancer_activation_key"),
                    public_values.get("loadbalancer_activation_key"),
                    secret_values.get("loadbalancer_activation_key"),
                )
                if loadbalancer_activation_key is not None:
                    vault_data["vault_capsule_loadbalancer_activation_key"] = QuotedString(
                        str(loadbalancer_activation_key)
                    )
                    vars_data["capsule_install_loadbalancer_activation_key"] = vault_ref(
                        "vault_capsule_loadbalancer_activation_key"
                    )
                    vault_data_changed = True
                    vars_data_changed = True
                vg_name = first_present(
                    public_values.get("capsule_install_vg_name"),
                    public_values.get("capsule_vg_name"),
                )
                if vg_name is not None:
                    vars_data["capsule_install_vg_name"] = str(vg_name)
                    vars_data_changed = True
                for size_key, var_key in (
                    ("capsule_pulp_size", "capsule_install_pulp_size"),
                    ("capsule_pgsql_size", "capsule_install_pgsql_size"),
                ):
                    size_value = first_present(
                        public_values.get(var_key),
                        public_values.get(size_key),
                    )
                    if size_value is not None:
                        vars_data[var_key] = QuotedString(str(size_value))
                        vars_data_changed = True
                data_disk_min_size = first_present(
                    public_values.get("capsule_install_data_disk_min_size"),
                    public_values.get("capsule_data_disk_min_size"),
                )
                if data_disk_min_size is not None:
                    vars_data["capsule_install_data_disk_min_size"] = int(data_disk_min_size)
                    vars_data_changed = True
                data_device_name = first_present(
                    public_values.get("capsule_install_data_device_name"),
                    public_values.get("capsule_data_device_name"),
                )
                if data_device_name is not None:
                    vars_data["capsule_install_data_device_name"] = str(data_device_name)
                    vars_data_changed = True
                data_device = first_present(
                    public_values.get("capsule_install_data_device"),
                    public_values.get("capsule_data_device"),
                )
                if data_device is not None:
                    vars_data["capsule_install_data_device"] = str(data_device)
                    vars_data_changed = True
                req_dirs = first_present(
                    public_values.get("capsule_install_req_dirs"),
                    public_values.get("capsule_req_dirs"),
                )
                if req_dirs:
                    vars_data["capsule_install_req_dirs"] = copy.deepcopy(req_dirs)
                    vars_data_changed = True
                if public_values.get("lifecycle_environments") is not None:
                    vars_data["capsule_install_lifecycle_environments"] = copy.deepcopy(
                        public_values["lifecycle_environments"]
                    )
                    vars_data_changed = True
                if public_values.get("capsule_install_sync_wait_time") is not None:
                    vars_data["capsule_install_sync_wait_time"] = int(
                        public_values["capsule_install_sync_wait_time"]
                    )
                    vars_data_changed = True
                if "capsule_install_setup_insights" in public_values:
                    vars_data["capsule_install_setup_insights"] = as_bool(
                        public_values["capsule_install_setup_insights"], False
                    )
                    vars_data_changed = True
                if (
                    "satellite_haproxy" in public_values
                    or "capsule_install_satellite_haproxy" in public_values
                ):
                    vars_data["capsule_install_satellite_haproxy"] = as_bool(
                        first_present(
                            public_values.get("capsule_install_satellite_haproxy"),
                            public_values.get("satellite_haproxy"),
                        ),
                        False,
                    )
                    vars_data_changed = True
                loadbalancer_fqdn = first_present(
                    public_values.get("capsule_install_loadbalancer_fqdn"),
                    public_values.get("loadbalancer_fqdn"),
                )
                if loadbalancer_fqdn is not None:
                    vars_data["capsule_install_loadbalancer_fqdn"] = str(loadbalancer_fqdn)
                    vars_data_changed = True
            vars_data.pop("oidc", None)

        if component == "cert_manager":
            if public_values.get("mode"):
                vars_data["ocp_cert_manager_mode"] = public_values["mode"]
            if public_values.get("idm_acme_directory_url"):
                vars_data.setdefault("idm", {})
                vars_data["idm"]["acme_directory_url"] = public_values["idm_acme_directory_url"]
            # Prefer uploaded CA PEM → files/certs/idm-root-ca.crt in the playbook repo.
            ca_b64 = first_present(
                public_values.get("idm_ca_bundle_content_base64"),
                secret_values.get("idm_ca_bundle_content_base64"),
                cfg.get("idm_ca_bundle_content_base64"),
            )
            if ca_b64:
                project_dir = env_dir.parents[2] if len(env_dir.parents) >= 3 else env_dir
                certs_dir = project_dir / "files" / "certs"
                certs_dir.mkdir(parents=True, exist_ok=True)
                ca_name = safe_upload_filename(
                    first_present(
                        public_values.get("idm_ca_bundle_filename"),
                        cfg.get("idm_ca_bundle_filename"),
                        "idm-root-ca.crt",
                    ),
                    "idm-root-ca.crt",
                )
                ca_target = certs_dir / ca_name
                try:
                    ca_target.write_bytes(base64.b64decode(str(ca_b64), validate=True))
                except (binascii.Error, ValueError) as exc:
                    raise SystemExit(
                        f"Invalid base64 IdM CA upload for {ca_target}: {exc}"
                    ) from exc
                try:
                    ca_pem_text = ca_target.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    ca_pem_text = ""
                ca_target.chmod(0o644)
                vars_data.setdefault("idm", {})
                vars_data["idm"]["ca_bundle_file"] = f"files/certs/{ca_name}"
                vars_data["idm_ca_bundle_file"] = f"files/certs/{ca_name}"
                # Embed PEM so Contoller jobs do not depend on cwd / project layout.
                if ca_pem_text.strip():
                    vars_data["idm"]["ca_bundle_pem"] = ca_pem_text
                    vars_data["idm_ca_bundle_pem"] = ca_pem_text
                vars_data_changed = True
            elif public_values.get("idm_ca_bundle_file"):
                vars_data.setdefault("idm", {})
                vars_data["idm"]["ca_bundle_file"] = public_values["idm_ca_bundle_file"]
                vars_data["idm_ca_bundle_file"] = public_values["idm_ca_bundle_file"]
                # If file already exists in the generated repo, also embed PEM.
                project_dir = env_dir.parents[2] if len(env_dir.parents) >= 3 else env_dir
                existing_ca = project_dir / str(public_values["idm_ca_bundle_file"])
                if existing_ca.is_file():
                    try:
                        ca_pem_text = existing_ca.read_text(encoding="utf-8")
                    except UnicodeDecodeError:
                        ca_pem_text = ""
                    if ca_pem_text.strip():
                        vars_data["idm"]["ca_bundle_pem"] = ca_pem_text
                        vars_data["idm_ca_bundle_pem"] = ca_pem_text
                        vars_data_changed = True
            if public_values.get("awspca_namespace"):
                vars_data["ocp_awspca_namespace"] = public_values["awspca_namespace"]
            if public_values.get("awspca_secret_name"):
                vars_data["ocp_awspca_secret_name"] = public_values["awspca_secret_name"]
            if public_values.get("awspca_issuer_name"):
                vars_data["ocp_awspca_issuer_name"] = public_values["awspca_issuer_name"]
            if public_values.get("awspca_region"):
                vars_data["ocp_awspca_region"] = public_values["awspca_region"]
            if public_values.get("awspca_pca_arn"):
                vars_data["ocp_awspca_pca_arn"] = public_values["awspca_pca_arn"]
            if public_values.get("tls_crt"):
                vault_data["tls_crt"] = public_values["tls_crt"]
            # Never persist the raw base64 upload into group_vars (file is enough).
            for drop_key in (
                "idm_ca_bundle_content_base64",
                "idm_ca_bundle_filename",
            ):
                passthrough_public_values.pop(drop_key, None)
                vars_data.pop(drop_key, None)
                if isinstance(vars_data.get("component_config", {}).get(component), dict):
                    vars_data["component_config"][component].pop(drop_key, None)
            # Backfill embedded PEM from repo file so Contoller never depends on cwd.
            idm_block = vars_data.setdefault("idm", {})
            if not str(idm_block.get("ca_bundle_pem") or "").strip():
                project_dir = env_dir.parents[2] if len(env_dir.parents) >= 3 else env_dir
                candidates = []
                configured = first_present(
                    idm_block.get("ca_bundle_file"),
                    vars_data.get("idm_ca_bundle_file"),
                    public_values.get("idm_ca_bundle_file"),
                )
                if configured:
                    candidates.append(project_dir / str(configured))
                candidates.extend(
                    [
                        project_dir / "files" / "certs" / "ca.crt",
                        project_dir / "files" / "certs" / "idm-root-ca.crt",
                    ]
                )
                for candidate in candidates:
                    if candidate.is_file():
                        try:
                            pem = candidate.read_text(encoding="utf-8")
                        except UnicodeDecodeError:
                            pem = ""
                        if pem.strip():
                            idm_block["ca_bundle_pem"] = pem
                            vars_data["idm_ca_bundle_pem"] = pem
                            idm_block["ca_bundle_file"] = str(
                                candidate.relative_to(project_dir)
                            )
                            vars_data["idm_ca_bundle_file"] = idm_block["ca_bundle_file"]
                            vars_data_changed = True
                            break

        if component == "kafka":
            # Certified Operators catalog serves 3.2/3.3; channel 2.11 is dead and
            # leaves Subscriptions in ResolutionFailed.
            channel = str(
                first_present(
                    public_values.get("operator_channel"),
                    vars_data.get("operator_channel"),
                    "3.3",
                )
            ).strip()
            if (not channel) or channel.startswith("2."):
                channel = "3.3"
            vars_data["operator_channel"] = channel
            vars_data.setdefault("component_config", {}).setdefault("kafka", {})
            vars_data["component_config"]["kafka"]["operator_channel"] = channel
            vars_data["kafka_install_external_tls"] = False
            vars_data["kafka_install_use_ingress_cert"] = True
            vars_data_changed = True

        if component == "grafana":
            # Always rewrite — stale vars_grafana.yml with "5.20.0" wins over defaults
            # because bootstrap_resolve_component will not clobber defined vars.
            vars_data["operator_channel"] = "v5"
            vars_data["operator_name"] = "grafana-operator"
            vars_data["operator_source"] = "community-operators"
            vars_data["operator_source_namespace"] = "openshift-marketplace"
            vars_data["operator_csv_contains"] = "grafana-operator"
            vars_data["operator_name_substring"] = "grafana-operator"
            vars_data.setdefault("component_config", {}).setdefault("grafana", {})
            vars_data["component_config"]["grafana"]["operator_channel"] = "v5"
            vars_data.setdefault("components_env", {}).setdefault("grafana", {})
            vars_data["components_env"]["grafana"]["operator_channel"] = "v5"
            vars_data_changed = True

        if component == "eck":
            # Never pin a dead startingCSV; wait accepts any Succeeded eck CSV.
            vars_data["operator_starting_csv"] = ""
            vars_data["operator_channel"] = str(
                first_present(vars_data.get("operator_channel"), "stable")
            )
            vars_data.setdefault("component_config", {}).setdefault("eck", {})
            vars_data["component_config"]["eck"]["operator_starting_csv"] = ""
            vars_data_changed = True

        if component == "idm":
            vars_data.setdefault("components_env", {}).setdefault("idm", {})
            public_values.pop("storage", None)
            vars_data["component_config"][component].pop("storage", None)
            vars_data.pop("storage", None)
            vars_data["components_env"]["idm"].pop("storage", None)
            if public_values.get("hostname"):
                vars_data["components_env"]["idm"]["hostname"] = public_values["hostname"]
                vars_data["idm_hostname"] = public_values["hostname"]
                vars_data["idm_server_name"] = public_values["hostname"]
                vars_data["idm_configure_replica_server"] = public_values["hostname"]
                vars_data["ipaclient_servers"] = [public_values["hostname"]]
                vars_data["ipaclient_no_dns_lookup"] = True
            if public_values.get("domain"):
                vars_data["components_env"]["idm"]["domain"] = public_values["domain"]
                vars_data["idm_domain"] = public_values["domain"]
                vars_data["idm_configure_replica_domain"] = public_values["domain"]
                vars_data["ipaclient_domain"] = public_values["domain"]
            if public_values.get("realm"):
                vars_data["components_env"]["idm"]["realm"] = public_values["realm"]
                vars_data["idm_realm"] = public_values["realm"]
                vars_data["idm_configure_replica_realm"] = public_values["realm"]
                vars_data["ipaclient_realm"] = public_values["realm"]
            elif public_values.get("domain"):
                vars_data["ipaclient_realm"] = str(public_values["domain"]).upper()
                vars_data["idm_realm"] = str(public_values["domain"]).upper()
            if public_values.get("replica_hostname"):
                vars_data["idm_replica_hostname"] = public_values["replica_hostname"]
                vars_data["idm_configure_replica_hostname"] = public_values["replica_hostname"]
            if "replica_install_dns" in public_values:
                vars_data["idm_replica_install_dns"] = public_values["replica_install_dns"]
                vars_data["idm_configure_replica_setup_dns"] = public_values["replica_install_dns"]
            if "replica_install_ca" in public_values:
                vars_data["idm_replica_install_ca"] = public_values["replica_install_ca"]
                vars_data["idm_configure_replica_setup_ca"] = public_values["replica_install_ca"]
            if "auto_forwarders" in public_values:
                vars_data["idm_auto_forwarders"] = public_values["auto_forwarders"]
                vars_data["idm_configure_replica_auto_forwarders"] = (
                    public_values["auto_forwarders"]
                )
            if public_values.get("custom_cert_file"):
                vars_data["idm_custom_cert_file"] = public_values["custom_cert_file"]
            if public_values.get("custom_cert_key_file"):
                vars_data["idm_custom_cert_key_file"] = public_values["custom_cert_key_file"]
            if public_values.get("custom_cert_chain_file"):
                vars_data["idm_custom_cert_chain_file"] = public_values["custom_cert_chain_file"]
            if public_values.get("ad_domain"):
                vars_data["idm_ad_trust_ad_domain"] = public_values["ad_domain"]
                vars_data["idm_ad_trust_ad_realm"] = str(public_values["ad_domain"]).upper()
            if public_values.get("ad_dc_hostname"):
                vars_data["idm_ad_trust_ad_dc_hostname"] = public_values["ad_dc_hostname"]
            if public_values.get("ad_dc_ip"):
                vars_data["idm_ad_trust_ad_dc_ip"] = public_values["ad_dc_ip"]
            if public_values.get("ad_admin"):
                vars_data["idm_ad_trust_ad_admin"] = public_values["ad_admin"]
            if "ad_two_way" in public_values:
                vars_data["idm_ad_trust_two_way"] = public_values["ad_two_way"]
            if public_values.get("ad_map_group"):
                vars_data["idm_ad_trust_map_ad_group"] = public_values["ad_map_group"]
            if public_values.get("ad_map_admins_group"):
                vars_data["idm_ad_trust_map_ad_admins_group"] = public_values["ad_map_admins_group"]
            if "ad_configure_groups" in public_values:
                vars_data["idm_ad_trust_configure_groups"] = public_values["ad_configure_groups"]
            _idm_skip_tls = as_bool(public_values.get("skip_tls_verify"), False)
            vars_data["idm_skip_tls_verify"] = _idm_skip_tls
            vars_data["idm_validate_certs"] = not _idm_skip_tls
            # IdM DNS talks to the IPA API over HTTPS and reads this role knob.
            vars_data["idm_dns_validate_certs"] = not _idm_skip_tls
            vars_data["components_env"]["idm"]["skip_tls_verify"] = _idm_skip_tls
            vars_data["components_env"]["idm"]["validate_certs"] = not _idm_skip_tls

        if component == "rhel":
            vars_data.setdefault("components_env", {}).setdefault("rhel", {})
            vars_data["components_env"]["rhel"].update(public_values)

        if component == "stig":
            rhel_values = (preflight.get("component_config") or {}).get("rhel") or {}
            if rhel_values.get("compliance_profile"):
                vars_data["compliance_profile"] = rhel_values["compliance_profile"]
            if rhel_values.get("stig_profile"):
                vars_data["stig_profile"] = rhel_values["stig_profile"]
                vars_data["rhel_stig_profile"] = rhel_values["stig_profile"]
            if rhel_values.get("stig_engine"):
                vars_data["stig_engine"] = rhel_values["stig_engine"]
                vars_data.setdefault("components_env", {}).setdefault("rhel", {})
                vars_data["components_env"]["rhel"]["stig_engine"] = rhel_values["stig_engine"]
            if public_values.get("profile"):
                vars_data["stig_profile"] = public_values["profile"]
                vars_data["rhel_stig_profile"] = public_values["profile"]
            if public_values.get("stig_engine"):
                vars_data["stig_engine"] = public_values["stig_engine"]
                vars_data.setdefault("components_env", {}).setdefault("rhel", {})
                vars_data["components_env"]["rhel"]["stig_engine"] = public_values["stig_engine"]
            # The old ``remediate`` boolean is intentionally not mapped. A host
            # change now needs mode=remediate plus explicit approval, so an old
            # export falls back to the audit-only default.
            stig_mode = str(public_values.get("mode") or "").strip().lower()
            if stig_mode in ("audit", "prepare", "remediate", "verify"):
                vars_data["stig_mode"] = stig_mode
            for key in ("remediation_approved", "recovery_confirmed"):
                if public_values.get(key) is not None:
                    # Only an explicit true approves; anything unclear is false.
                    vars_data["stig_" + key] = as_bool(public_values[key], False)
            for key in ("controls", "allow_protected"):
                if public_values.get(key) is not None:
                    vars_data["stig_" + key] = stig_control_list(public_values[key])

        if component in ("quay", "kafka", "acs", "acm") and vars_data.get("storage"):
            normalized_storage = effective_storage_class(preflight, vars_data.get("storage"))
            if normalized_storage != vars_data.get("storage"):
                if normalized_storage:
                    vars_data["storage"] = normalized_storage
                    vars_data.setdefault("components_env", {}).setdefault(component, {})
                    vars_data["components_env"][component]["storage"] = normalized_storage
                else:
                    vars_data.pop("storage", None)
                    if component in vars_data.get("components_env", {}):
                        vars_data["components_env"][component].pop("storage", None)
                    vars_data.get("component_config", {}).get(component, {}).pop("storage", None)
                vars_data_changed = True

        if component in ("389ds", "dirsrv"):
            # Passwords live under vault_dirsrv.yml -> dirsrv: { ... }.
            dirsrv_block = vault_data.get("dirsrv")
            if not isinstance(dirsrv_block, dict):
                dirsrv_block = {}
                vault_data["dirsrv"] = dirsrv_block
            mgr_password = first_present(
                secret_values.get("ocp_dirsrv_manager_password"),
                secret_values.get("manager_password"),
                secret_values.get("dm_password"),
                public_values.get("ocp_dirsrv_manager_password"),
                public_values.get("manager_password"),
                dirsrv_block.get("ocp_dirsrv_manager_password"),
            )
            if mgr_password is not None:
                dirsrv_block["ocp_dirsrv_manager_password"] = str(mgr_password)
                vault_data_changed = True
            repl_password = first_present(
                secret_values.get("repl_manager_password"),
                public_values.get("repl_manager_password"),
                dirsrv_block.get("repl_manager_password"),
            )
            if repl_password is not None:
                dirsrv_block["repl_manager_password"] = str(repl_password)
                vault_data_changed = True
            if not first_present(dirsrv_block.get("ocp_dirsrv_manager_password")):
                fail_missing_password(
                    "389ds",
                    "component_config.389ds.ocp_dirsrv_manager_password "
                    "(or manager_password / dm_password)",
                )

        write_yaml(vars_path, vars_data, "0644")
        if vault_data_changed:
            write_yaml(vault_path, vault_data, "0600")

    if secret_values:
        vault_data.setdefault("component_vault_config", {})
        # Keep non-empty secrets only in component_vault_config so blank
        # preflight fields never erase an already-generated credential.
        _nonempty_secrets = {
            k: v
            for k, v in secret_values.items()
            if v is not None and str(v).strip() != ""
        }
        vault_data["component_vault_config"][component] = {
            **vault_data["component_vault_config"].get(component, {}),
            **_nonempty_secrets,
        }

        for k, v in _nonempty_secrets.items():
            vault_data[k] = v

        if component == "aap":
            _aap_pw = first_present(secret_values.get("admin_password"))
            if _aap_pw is not None:
                vault_data["aap_admin_password"] = _aap_pw
                vault_data["vault_controller_password"] = _aap_pw
            vault_data.pop("admin_password", None)
            vault_data_changed = True

        if component == "satellite":
            if secret_values.get("service_account_password") is not None:
                vault_data["vault_satellite_service_account_password"] = (
                    secret_values["service_account_password"]
                )
                vault_data["satellite_config_password"] = secret_values[
                    "service_account_password"
                ]
                vault_data_changed = True
            if secret_values.get("admin_password") is not None:
                vault_data["vault_satellite_admin_password"] = secret_values["admin_password"]
                vault_data["satellite_config_admin_password"] = secret_values["admin_password"]
                vault_data["satellite_install_admin_password"] = secret_values["admin_password"]
                vault_data_changed = True
            # Client registration needs an API password. When only admin_password was
            # filled (Server Install), reuse it for the service-account/reg vault key.
            if not first_present(
                vault_data.get("vault_satellite_service_account_password"),
                secret_values.get("service_account_password"),
            ) and first_present(
                vault_data.get("vault_satellite_admin_password"),
                secret_values.get("admin_password"),
            ):
                admin_pw = first_present(
                    vault_data.get("vault_satellite_admin_password"),
                    secret_values.get("admin_password"),
                )
                vault_data["vault_satellite_service_account_password"] = admin_pw
                vault_data["satellite_config_password"] = admin_pw
                vault_data_changed = True
            rhn_org_id = first_present(
                public_values.get("satellite_install_rhn_org_id"),
                public_values.get("rhn_org_id"),
                public_values.get("org_id"),
                public_values.get("redhat_org_id"),
                public_values.get("satellite_rhn_org_id"),
                public_values.get("satellite_install_rhn_org_id"),
                secret_values.get("rhn_org_id"),
                secret_values.get("org_id"),
                secret_values.get("redhat_org_id"),
                secret_values.get("satellite_rhn_org_id"),
                secret_values.get("satellite_install_rhn_org_id"),
                secret_values.get("satellite_install_rhn_org_id"),
            )
            if rhn_org_id is not None:
                vault_data["vault_satellite_rhn_org_id"] = QuotedString(str(rhn_org_id))
                vault_data["satellite_install_rhn_org_id"] = QuotedString(str(rhn_org_id))
                vars_data["satellite_install_rhn_org_id"] = vault_ref("vault_satellite_rhn_org_id")
                vars_data["satellite_install_rhn_connected"] = True
                vars_data_changed = True
                vault_data_changed = True

            rhn_activation_key = first_present(
                secret_values.get("satellite_install_rhn_activation_key"),
                secret_values.get("admin_rhn_activation_key"),
                secret_values.get("satellite_admin_rhn_activation_key"),
                secret_values.get("satellite_install_admin_rhn_activation_key"),
                secret_values.get("rhn_activation_key"),
                secret_values.get("admin_activation_key"),
                public_values.get("admin_rhn_activation_key"),
                public_values.get("satellite_admin_rhn_activation_key"),
                public_values.get("satellite_install_admin_rhn_activation_key"),
                public_values.get("satellite_install_rhn_activation_key"),
                public_values.get("rhn_activation_key"),
                public_values.get("admin_activation_key"),
            )
            if rhn_activation_key is not None:
                vault_data["vault_satellite_rhn_activation_key"] = QuotedString(
                    str(rhn_activation_key))
                vault_data["satellite_install_rhn_activation_key"] = QuotedString(
                    str(rhn_activation_key))
                vars_data["satellite_install_rhn_activation_key"] = vault_ref(
                    "vault_satellite_rhn_activation_key")
                vars_data["satellite_install_rhn_connected"] = True
                vars_data_changed = True
                vault_data_changed = True

            client_activation_key = first_present(
                secret_values.get("activation_key"),
                secret_values.get("satellite_activation_key"),
                secret_values.get("client_activation_key"),
                secret_values.get("rhel_sat_reg_activation_key_name"),
                public_values.get("activation_key"),
                public_values.get("satellite_activation_key"),
                public_values.get("client_activation_key"),
                public_values.get("rhel_sat_reg_activation_key_name"),
            )
            if client_activation_key is not None:
                vars_data["satellite_activation_key"] = QuotedString(str(client_activation_key))
                vars_data["rhel_sat_reg_activation_key_name"] = QuotedString(
                    str(client_activation_key))
                vars_data_changed = True

            if vars_data_changed:
                write_yaml(vars_path, vars_data, "0644")

        if component == "cert_manager":
            if secret_values.get("tls_key") is not None:
                vault_data["tls_key"] = secret_values["tls_key"]

        if component == "idm":
            if secret_values.get("admin_password") is not None:
                vault_data["vault_idm_admin_password"] = secret_values["admin_password"]
                vault_data["ipaadmin_password"] = secret_values["admin_password"]
                vault_data["idm_server_ipaadmin_password"] = secret_values["admin_password"]
                vault_data["idm_configure_replica_admin_password"] = secret_values["admin_password"]
                vault_data["idm_ad_trust_ipa_admin_password"] = secret_values["admin_password"]
            if secret_values.get("directory_manager_password") is not None:
                vault_data["vault_idm_directory_manager_password"] = (
                    secret_values["directory_manager_password"]
                )
                vault_data["idm_configure_replica_dm_password"] = (
                    secret_values["directory_manager_password"]
                )
            if secret_values.get("ad_admin_password") is not None:
                vault_data["vault_ad_trust_admin_password"] = secret_values["ad_admin_password"]
                vault_data["idm_ad_trust_ad_admin_password"] = secret_values["ad_admin_password"]

        if component in (
            "ec2_ami_copy",
            "ec2_instance",
            "s3_bucket_policy",
            "aws",
            "cert_manager",
        ):
            merge_shared_aws_vault({**public_values, **secret_values})

        if component in ("ec2_ami_copy", "ec2_instance", "s3_bucket_policy"):
            if vault_path.exists():
                vault_path.unlink()
        elif component != "aws":
            write_yaml(vault_path, vault_data, "0600")


component_options = preflight.get("component_options") or {}
openshift_options = set(component_options.get("openshift") or [])
openshift = preflight.get("openshift") or {}

# Shared connection files (infra_config_vars.yml + vault_openshift.yml) are
# required by Virt and other OCP playbooks even when the OpenShift *platform*
# group is not selected. Always refresh host/token/TLS from preflight.openshift.
_openshift_api_host = first_present(
    openshift.get("api_host"),
    openshift.get("host"),
)
if openshift and (
    _openshift_api_host
    or openshift.get("token") is not None
    or openshift.get("apps_domain") is not None
):
    infra_path = env_dir / "infra_config_vars.yml"
    infra_data = load_yaml(infra_path) if infra_path.exists() else {}
    if not isinstance(infra_data, dict):
        infra_data = {}
    if _openshift_api_host:
        infra_data["api_host"] = str(_openshift_api_host)
        infra_data["host"] = str(_openshift_api_host)
    if preflight.get("domain") is not None:
        infra_data["domain"] = preflight.get("domain")
    if openshift.get("apps_domain") is not None:
        infra_data["apps_domain"] = openshift.get("apps_domain")
        infra_data["app_domain"] = openshift.get("apps_domain")
    _skip_tls = bool(openshift.get("skip_tls_verify", True))
    infra_data["skip_tls_verify"] = _skip_tls
    infra_data["verify_ssl"] = not _skip_tls
    infra_data["validate_certs"] = not _skip_tls
    write_yaml(infra_path, infra_data, "0600")

# Platform-specific vars_openshift.yml (HTPasswd, NFS, banner, …) only when the
# OpenShift platform group is selected. Shared auth above already ran.
if openshift and "openshift" in selected_components:
    vars_path = env_dir / "vars_openshift.yml"
    vault_path = env_dir / "vault_openshift.yml"

    vars_data = load_yaml(vars_path)
    vault_data = load_yaml(vault_path)

    if openshift.get("api_host") is not None:
        vars_data["api_host"] = openshift.get("api_host")
        vars_data["host"] = openshift.get("api_host")

    if preflight.get("domain") is not None:
        vars_data["domain"] = preflight.get("domain")

    if openshift.get("apps_domain") is not None:
        vars_data["apps_domain"] = openshift.get("apps_domain")
        vars_data["app_domain"] = openshift.get("apps_domain")

    skip_tls_verify = bool(openshift.get("skip_tls_verify", True))
    vars_data["skip_tls_verify"] = skip_tls_verify
    vars_data["verify_ssl"] = not skip_tls_verify
    vars_data["validate_certs"] = not skip_tls_verify

    if openshift.get("token") is not None:
        vault_data["token"] = openshift.get("token")
        vault_data["openshift_token"] = openshift.get("token")

    use_kubeconfig = as_bool(openshift.get("use_kubeconfig"), False)
    kubeconfig_content = first_present(
        openshift.get("kubeconfig_content"),
        openshift.get("kubeconfig"),
    )
    if use_kubeconfig and kubeconfig_content is not None:
        vault_data["openshift_kubeconfig"] = kubeconfig_content
        vault_data["kubeconfig_content"] = kubeconfig_content
        vars_data["openshift_use_kubeconfig"] = True
    else:
        vault_data.pop("openshift_kubeconfig", None)
        vault_data.pop("kubeconfig_content", None)
        vars_data.pop("openshift_use_kubeconfig", None)

    vars_data["openshift_install_htpasswd_during_bootstrap"] = as_bool(
        openshift.get("install_htpasswd_during_bootstrap"),
        False,
    )
    vars_data["openshift_install_nfs_during_bootstrap"] = as_bool(
        openshift.get("install_nfs_during_bootstrap"),
        "nfs_csi" in openshift_options,
    )
    vars_data["openshift_install_image_registry_during_bootstrap"] = as_bool(
        openshift.get("install_image_registry_during_bootstrap"),
        "integrated_image_registry" in openshift_options,
    )

    if "integrated_image_registry" in openshift_options:
        vars_data["ocp_image_registry_enabled"] = True
        vars_data["openshift_integrated_registry_enabled"] = True
        default_route = as_bool(
            first_present(
                openshift.get("integrated_registry_default_route"),
                openshift.get("openshift_integrated_registry_default_route"),
                openshift.get("ocp_image_registry_default_route"),
            ),
            True,
        )
        vars_data["ocp_image_registry_default_route"] = default_route
        vars_data["openshift_integrated_registry_default_route"] = default_route
    else:
        vars_data.pop("ocp_image_registry_enabled", None)
        vars_data.pop("openshift_integrated_registry_enabled", None)
        vars_data.pop("ocp_image_registry_default_route", None)
        vars_data.pop("openshift_integrated_registry_default_route", None)
        vars_data.pop("openshift_install_image_registry_during_bootstrap", None)

    if "nfs_csi" in openshift_options:
        nfs_server = first_present(
            openshift.get("nfs_server"),
            openshift.get("ocp_nfs_storage_server"),
        )
        nfs_share = first_present(
            openshift.get("nfs_share"),
            openshift.get("ocp_nfs_storage_share"),
        )
        if nfs_server is not None:
            vars_data["ocp_nfs_storage_server"] = str(nfs_server)
            vars_data["nfs_server"] = str(nfs_server)
        if nfs_share is not None:
            vars_data["ocp_nfs_storage_share"] = str(nfs_share)
            vars_data["nfs_share"] = str(nfs_share)
        vars_data["ocp_nfs_storage_class_name"] = str(
            first_present(
                openshift.get("nfs_storage_class_name"),
                openshift.get("ocp_nfs_storage_class_name"),
                "nfs-storage",
            )
        )
        vars_data["ocp_nfs_storage_driver_version"] = str(
            first_present(
                openshift.get("nfs_driver_version"),
                openshift.get("ocp_nfs_storage_driver_version"),
                "4.11.0",
            )
        )
        vars_data["ocp_nfs_storage_nfs_version"] = str(
            first_present(
                openshift.get("nfs_version"),
                openshift.get("ocp_nfs_storage_nfs_version"),
                "4.1",
            )
        )
        vars_data["ocp_nfs_storage_create_test_namespace"] = as_bool(
            openshift.get("nfs_create_test_namespace"),
            True,
        )
        vars_data["ocp_nfs_storage_create_test_pvc"] = as_bool(
            openshift.get("nfs_create_test_pvc"),
            False,
        )
        vars_data["ocp_nfs_storage_test_namespace"] = str(
            first_present(
                openshift.get("nfs_test_namespace"),
                "ado-nfs-csi-test",
            )
        )
        # Dedicated claim name — never default to an existing application PVC.
        vars_data["ocp_nfs_storage_test_pvc_name"] = str(
            first_present(
                openshift.get("nfs_test_pvc_name"),
                openshift.get("ocp_nfs_storage_test_pvc_name"),
                "ado-nfs-csi-test-pvc",
            )
        )
        vars_data["ocp_nfs_storage_test_pvc_size"] = str(
            first_present(
                openshift.get("nfs_test_pvc_size"),
                openshift.get("ocp_nfs_storage_test_pvc_size"),
                "1Gi",
            )
        )
    else:
        for nfs_key in (
            "ocp_nfs_storage_server",
            "nfs_server",
            "ocp_nfs_storage_share",
            "nfs_share",
            "ocp_nfs_storage_class_name",
            "ocp_nfs_storage_driver_version",
            "ocp_nfs_storage_nfs_version",
            "ocp_nfs_storage_create_test_namespace",
            "ocp_nfs_storage_create_test_pvc",
            "ocp_nfs_storage_test_namespace",
            "ocp_nfs_storage_test_pvc_name",
            "ocp_nfs_storage_test_pvc_size",
        ):
            vars_data.pop(nfs_key, None)

    vars_data["openshift_install_iscsi_during_bootstrap"] = as_bool(
        openshift.get("install_iscsi_during_bootstrap"),
        "iscsi_csi" in openshift_options,
    )

    if "iscsi_csi" in openshift_options:
        iscsi_host = first_present(
            openshift.get("iscsi_dsm_host"),
            openshift.get("ocp_iscsi_storage_dsm_host"),
        )
        iscsi_user = first_present(
            openshift.get("iscsi_dsm_username"),
            openshift.get("ocp_iscsi_storage_dsm_username"),
        )
        iscsi_pass = first_present(
            openshift.get("iscsi_dsm_password"),
            openshift.get("ocp_iscsi_storage_dsm_password"),
        )
        if iscsi_host is not None:
            vars_data["ocp_iscsi_storage_dsm_host"] = str(iscsi_host)
            vars_data["iscsi_dsm_host"] = str(iscsi_host)
        if iscsi_user is not None:
            vault_data["ocp_iscsi_storage_dsm_username"] = str(iscsi_user)
            vault_data["iscsi_dsm_username"] = str(iscsi_user)
        if iscsi_pass is not None:
            vault_data["ocp_iscsi_storage_dsm_password"] = str(iscsi_pass)
            vault_data["iscsi_dsm_password"] = str(iscsi_pass)
        vars_data["ocp_iscsi_storage_dsm_port"] = int(
            first_present(
                openshift.get("iscsi_dsm_port"),
                openshift.get("ocp_iscsi_storage_dsm_port"),
                5000,
            )
        )
        vars_data["ocp_iscsi_storage_dsm_https"] = as_bool(
            openshift.get("iscsi_dsm_https"),
            False,
        )
        vars_data["ocp_iscsi_storage_class_name"] = str(
            first_present(
                openshift.get("iscsi_storage_class_name"),
                openshift.get("ocp_iscsi_storage_class_name"),
                "synology-iscsi-storage",
            )
        )
        vars_data["ocp_iscsi_storage_location"] = str(
            first_present(
                openshift.get("iscsi_location"),
                openshift.get("ocp_iscsi_storage_location"),
                "/volume1",
            )
        )
        vars_data["ocp_iscsi_storage_is_default"] = as_bool(
            openshift.get("iscsi_is_default"),
            True,
        )
        vars_data["ocp_iscsi_storage_install_snapshotter"] = as_bool(
            openshift.get("iscsi_install_snapshotter"),
            True,
        )
    else:
        for iscsi_key in (
            "ocp_iscsi_storage_dsm_host",
            "iscsi_dsm_host",
            "ocp_iscsi_storage_dsm_port",
            "ocp_iscsi_storage_dsm_https",
            "ocp_iscsi_storage_class_name",
            "ocp_iscsi_storage_location",
            "ocp_iscsi_storage_is_default",
            "ocp_iscsi_storage_install_snapshotter",
        ):
            vars_data.pop(iscsi_key, None)
        for iscsi_vault_key in (
            "ocp_iscsi_storage_dsm_username",
            "iscsi_dsm_username",
            "ocp_iscsi_storage_dsm_password",
            "iscsi_dsm_password",
        ):
            vault_data.pop(iscsi_vault_key, None)

    if "admin_htpasswd" in openshift_options:
        action = str(openshift.get("htpasswd_action") or "add").lower()
        if action not in ("add", "replace", "remove"):
            action = "add"
        vars_data["htpasswd_action"] = action
        idp_name = str(openshift.get("htpasswd_idp_name") or "htpasswd-admin").strip()
        if not idp_name:
            idp_name = "htpasswd-admin"
        secret_name = str(openshift.get("htpasswd_secret") or "").strip()
        if not secret_name:
            secret_name = f"{idp_name}-secret"
        vars_data["htpasswd_idp_name"] = idp_name
        vars_data["htpasswd_idp"] = idp_name
        vars_data["htpasswd_secret"] = secret_name
        users = openshift.get("htpasswd_users")
        normalized_users = []
        if isinstance(users, list):
            for user in users:
                if not isinstance(user, dict):
                    continue
                name = str(user.get("name") or "").strip()
                if not name:
                    continue
                password = str(user.get("password") or "").strip()
                if not password:
                    raise SystemExit(
                        f"Admin HTPasswd user '{name}' has an empty password. "
                        "Set a password in preflight (OpenShift → Admin HTPasswd); "
                        "there is no silent redhat123 default."
                    )
                normalized_users.append(
                    {
                        "name": name,
                        "password": password,
                        "role": user.get("role") or "cluster-admin",
                    }
                )
        if not normalized_users and (
            openshift.get("admin_username") or openshift.get("admin_password")
        ):
            admin_username = str(openshift.get("admin_username") or "admin").strip() or "admin"
            admin_password = str(openshift.get("admin_password") or "").strip()
            if not admin_password:
                raise SystemExit(
                    "Admin HTPasswd password is empty. "
                    "Set a password in preflight (OpenShift → Admin HTPasswd); "
                    "there is no silent redhat123 default."
                )
            normalized_users = [
                {
                    "name": admin_username,
                    "password": admin_password,
                    "role": openshift.get("admin_role") or "cluster-admin",
                }
            ]
        # Contoller JT uses component htpass_admin; env gen also creates admin_htpasswd stubs.
        htpass_vault_paths = [
            env_dir / "vault_htpass_admin.yml",
            env_dir / "vault_admin_htpasswd.yml",
        ]
        htpass_vars_paths = [
            env_dir / "vars_htpass_admin.yml",
            env_dir / "vars_admin_htpasswd.yml",
        ]
        htpass_public = {
            "htpasswd_action": action,
            "htpasswd_idp_name": idp_name,
            "htpasswd_idp": idp_name,
            "htpasswd_secret": secret_name,
        }
        if normalized_users:
            vault_data["htpasswd_users"] = normalized_users
            vault_data["htpasswd_pass"] = normalized_users[0].get("password") or ""
            for htpass_admin_vault_path in htpass_vault_paths:
                htpass_admin_vault = load_yaml(htpass_admin_vault_path)
                # Drop bogus stub keys (e.g. admin_htpasswd: redhat123 from old templates).
                htpass_admin_vault.pop("admin_htpasswd", None)
                htpass_admin_vault.pop("htpass_admin", None)
                htpass_admin_vault["htpasswd_users"] = copy.deepcopy(normalized_users)
                htpass_admin_vault["htpasswd_pass"] = normalized_users[0].get("password") or ""
                write_yaml(htpass_admin_vault_path, htpass_admin_vault, "0600")
            for htpass_admin_vars_path in htpass_vars_paths:
                write_yaml(htpass_admin_vars_path, copy.deepcopy(htpass_public), "0644")
        else:
            raise SystemExit(
                "Admin HTPasswd is selected but no users with name+password were provided. "
                "Add at least one user under OpenShift → Admin HTPasswd."
            )
    else:
        vars_data.pop("htpasswd_action", None)
        vars_data.pop("htpasswd_idp_name", None)
        vars_data.pop("htpasswd_idp", None)
        vars_data.pop("htpasswd_secret", None)
        vault_data.pop("htpasswd_users", None)
        vault_data.pop("htpasswd_pass", None)

    if "console_banner" in openshift_options and (
        openshift.get("banner_text")
        or str(openshift.get("banner_state") or "").lower() in ("delete", "absent")
    ):
        banner_state = str(openshift.get("banner_state") or "add").strip().lower()
        if banner_state in ("present",):
            banner_state = "add"
        if banner_state in ("new",):
            banner_state = "update"
        if banner_state in ("absent",):
            banner_state = "delete"
        if banner_state not in ("add", "update", "delete"):
            banner_state = "add"
        vars_data["state"] = banner_state
        vars_data["console_banner_state"] = banner_state
        vars_data["ocp_console_banner_state"] = banner_state
        if banner_state == "delete":
            # Delete only needs state; drop leftover text/colors from prior adds.
            for banner_key in (
                "ocp_console_banner_text",
                "console_banner_text",
                "ocp_console_banner_location",
                "console_banner_location",
                "ocp_console_banner_background_color",
                "console_banner_background_color",
                "ocp_console_banner_text_color",
                "console_banner_text_color",
            ):
                vars_data.pop(banner_key, None)
        else:
            if openshift.get("banner_text"):
                vars_data["ocp_console_banner_text"] = openshift.get("banner_text")
                vars_data["console_banner_text"] = openshift.get("banner_text")
            if openshift.get("banner_location"):
                vars_data["ocp_console_banner_location"] = openshift.get("banner_location")
            if openshift.get("banner_background_color"):
                vars_data["ocp_console_banner_background_color"] = openshift.get(
                    "banner_background_color"
                )
            if openshift.get("banner_text_color"):
                vars_data["ocp_console_banner_text_color"] = openshift.get(
                    "banner_text_color"
                )
    else:
        vars_data.pop("ocp_console_banner_text", None)
        vars_data.pop("console_banner_text", None)
        vars_data.pop("ocp_console_banner_location", None)
        vars_data.pop("ocp_console_banner_background_color", None)
        vars_data.pop("ocp_console_banner_text_color", None)
        vars_data.pop("state", None)
        vars_data.pop("console_banner_state", None)
        vars_data.pop("ocp_console_banner_state", None)

    write_yaml(vars_path, vars_data, "0644")
    write_yaml(vault_path, vault_data, "0600")

if "ldap_auth" in openshift_options:
    ldap_cfg = openshift.get("ldap_auth") or {}
    idp_name = str(
        first_present(
            ldap_cfg.get("idp_name"),
            "LDAP_IDM",
        )
    ).strip()
    ldap_config = {
        "enabled": "true",
        "vendor": "rhds",
        "connectionUrl": str(
            first_present(
                ldap_cfg.get("connection_url"),
                ldap_cfg.get("connectionUrl"),
            )
            or ""
        ),
        "bindDn": str(
            first_present(
                ldap_cfg.get("bind_dn"),
                ldap_cfg.get("bindDn"),
                "cn=Directory Manager",
            )
            or "cn=Directory Manager"
        ),
        "bindCredential": str(
            first_present(
                ldap_cfg.get("bind_credential"),
                ldap_cfg.get("bindCredential"),
                "",
            )
            or ""
        ),
        "usersDn": str(
            first_present(
                ldap_cfg.get("users_dn"),
                ldap_cfg.get("usersDn"),
            )
            or ""
        ),
        "authType": "simple",
        "usernameLDAPAttribute": str(
            first_present(
                ldap_cfg.get("username_ldap_attribute"),
                ldap_cfg.get("usernameLDAPAttribute"),
                "uid",
            )
            or "uid"
        ),
        "rdnLDAPAttribute": "uid",
        "uuidLDAPAttribute": "nsuniqueid",
        "userObjectClasses": "inetOrgPerson",
    }
    for ldap_vars_name in (
        "vars_ldap_auth_openshift.yml",
        "vars_openshift_ldap_auth.yml",
    ):
        ldap_vars_path = env_dir / ldap_vars_name
        ldap_vars = load_yaml(ldap_vars_path) if ldap_vars_path.exists() else {}
        if idp_name:
            ldap_vars.setdefault("openshift_ldap_auth", {})
            if isinstance(ldap_vars["openshift_ldap_auth"], dict):
                ldap_vars["openshift_ldap_auth"]["idp_name"] = idp_name
                if ldap_cfg.get("mapping_method"):
                    ldap_vars["openshift_ldap_auth"]["mapping_method"] = str(
                        ldap_cfg.get("mapping_method")
                    )
            ldap_vars.setdefault("components_env", {}).setdefault(
                "ldap_auth_openshift", {}
            )
            ldap_vars["components_env"]["ldap_auth_openshift"].setdefault(
                "openshift_ldap_auth", {}
            )
            ldap_vars["components_env"]["ldap_auth_openshift"]["openshift_ldap_auth"][
                "idp_name"
            ] = idp_name
            ldap_vars.setdefault("ocp_ldap_auth_config", {})
            if isinstance(ldap_vars["ocp_ldap_auth_config"], dict):
                ldap_vars["ocp_ldap_auth_config"]["idp_name"] = idp_name
        write_yaml(ldap_vars_path, ldap_vars, "0644")
    for ldap_vault_name in (
        "vault_ldap_auth_openshift.yml",
        "vault_openshift_ldap_auth.yml",
    ):
        ldap_vault_path = env_dir / ldap_vault_name
        ldap_vault = load_yaml(ldap_vault_path) if ldap_vault_path.exists() else {}
        existing = ldap_vault.get("ldap_config")
        if isinstance(existing, dict):
            merged = dict(existing)
            merged.update({k: v for k, v in ldap_config.items() if v not in (None, "")})
            # Keep existing bindCredential when form left password blank.
            if not str(ldap_config.get("bindCredential") or "").strip() and existing.get(
                "bindCredential"
            ):
                merged["bindCredential"] = existing.get("bindCredential")
            ldap_vault["ldap_config"] = merged
        else:
            ldap_vault["ldap_config"] = ldap_config
        write_yaml(ldap_vault_path, ldap_vault, "0600")


def pem_looks_like_certificate(value):
    return "BEGIN CERTIFICATE" in str(value or "")


def decode_ca_pem(value):
    """Return a PEM certificate bundle from raw PEM or base64. Never fetches a handshake."""
    text = str(value or "").strip()
    if not text:
        return ""
    if pem_looks_like_certificate(text):
        return text
    try:
        decoded = base64.b64decode(text, validate=False).decode("utf-8")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return ""
    decoded = decoded.strip()
    return decoded if pem_looks_like_certificate(decoded) else ""


def first_ca_pem_from_mapping(cfg):
    if not isinstance(cfg, dict):
        return ""
    for key in (
        "ocp_oidc_auth_ca_pem",
        "ca_pem",
        "idm_ca_bundle_pem",
        "ca_bundle_pem",
        "idm_ca_bundle_content_base64",
    ):
        pem = decode_ca_pem(cfg.get(key))
        if pem:
            return pem
    idm = cfg.get("idm")
    if isinstance(idm, dict):
        pem = decode_ca_pem(
            first_present(idm.get("ca_bundle_pem"), idm.get("idm_ca_bundle_pem"))
        )
        if pem:
            return pem
    return ""


def read_saved_ca_file(path_value):
    """Read a previously saved CA file path. Does not open a TLS connection."""
    raw = str(path_value or "").strip()
    if not raw:
        return ""
    candidate = Path(raw)
    if not candidate.is_file():
        project_dir = env_dir.parents[2] if len(env_dir.parents) >= 3 else env_dir
        candidate = project_dir / raw
    if not candidate.is_file():
        return ""
    try:
        text = candidate.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    text = text.strip()
    return text if pem_looks_like_certificate(text) else ""


def write_oauth_ca_pem(rhbk_vars, pem):
    if not pem:
        return
    rhbk_vars["idm_ca_bundle_pem"] = pem
    idm_block = rhbk_vars.get("idm")
    idm_block = dict(idm_block) if isinstance(idm_block, dict) else {}
    idm_block["ca_bundle_pem"] = pem
    rhbk_vars["idm"] = idm_block


def apply_supporting_rhbk_tls_for_oauth(rhbk_vars, rhbk_cfg, oauth_cfg):
    """Copy saved in-cluster RHBK TLS/CA settings onto vars the OAuth playbook loads."""
    rhbk_cfg = rhbk_cfg if isinstance(rhbk_cfg, dict) else {}
    oauth_cfg = oauth_cfg if isinstance(oauth_cfg, dict) else {}
    tls_mode = str(first_present(rhbk_cfg.get("tls_mode"), "edge")).strip().lower()
    if tls_mode not in ("edge", "cert_manager", "ingress_copy", "manual"):
        tls_mode = "edge"
    use_cm = as_bool(rhbk_cfg.get("cert_manager"), tls_mode == "cert_manager")
    use_ingress = as_bool(
        rhbk_cfg.get("ocp_rhbk_use_default_ingress_cert"),
        tls_mode == "ingress_copy",
    )
    if use_cm:
        tls_mode = "cert_manager"
        use_ingress = False
    elif use_ingress:
        tls_mode = "ingress_copy"
        use_cm = False
    rhbk_vars["tls_mode"] = tls_mode
    rhbk_vars["cert_manager"] = use_cm
    rhbk_vars["ocp_rhbk_use_default_ingress_cert"] = use_ingress
    rhbk_vars["ocp_rhbk_http_edge"] = tls_mode == "edge"
    issuer_kind = first_present(
        rhbk_cfg.get("ocp_rhbk_issuer_kind"),
        rhbk_cfg.get("issuer_kind"),
        "ClusterIssuer" if use_cm else None,
    )
    issuer_name = first_present(
        rhbk_cfg.get("ocp_rhbk_issuer_name"),
        rhbk_cfg.get("issuer_name"),
        "idm-acme" if use_cm else None,
    )
    if issuer_kind:
        rhbk_vars["ocp_rhbk_issuer_kind"] = str(issuer_kind)
    if issuer_name:
        rhbk_vars["ocp_rhbk_issuer_name"] = str(issuer_name)
    namespace = first_present(
        rhbk_cfg.get("namespace"),
        rhbk_cfg.get("name_space"),
        rhbk_cfg.get("keycloak_namespace"),
        "keycloak",
    )
    if namespace:
        rhbk_vars["name_space"] = str(namespace)
        rhbk_vars["keycloak_namespace"] = str(namespace)
        rhbk_vars["ocp_oidc_auth_keycloak_namespace"] = str(namespace)
    tls_secret = first_present(
        rhbk_cfg.get("ocp_rhbk_tls_secret_name"),
        rhbk_cfg.get("rhbk_tls_secret_name"),
        rhbk_cfg.get("tls_secret_name"),
        rhbk_cfg.get("tls_secret"),
        "keycloak-tls-secret",
    )
    if tls_secret:
        rhbk_vars["ocp_rhbk_tls_secret_name"] = str(tls_secret)
        rhbk_vars["rhbk_tls_secret_name"] = str(tls_secret)
        rhbk_vars["ocp_oidc_auth_keycloak_tls_secret"] = str(tls_secret)

    cm_cfg = (preflight.get("component_config") or {}).get("cert_manager") or {}
    explicit_pem = first_ca_pem_from_mapping(oauth_cfg)
    if explicit_pem:
        rhbk_vars["ocp_oidc_auth_ca_pem"] = explicit_pem
        write_oauth_ca_pem(rhbk_vars, explicit_pem)
        return
    pem = first_ca_pem_from_mapping(rhbk_cfg) or first_ca_pem_from_mapping(cm_cfg)
    if not pem and isinstance(cm_cfg, dict):
        pem = read_saved_ca_file(
            first_present(cm_cfg.get("idm_ca_bundle_file"), cm_cfg.get("ca_bundle_file"))
        )
    write_oauth_ca_pem(rhbk_vars, pem)


def apply_openshift_oauth_rhbk():
    """Write the vars the existing ``ocp_oidc_auth`` role reads for OpenShift OIDC.

    Runs after the component pass so the OpenShift OIDC settings are the last word
    on ``openshift_oidc_auth`` and the role's own ``ocp_oidc_auth_rhbk_*`` inputs.

    * RHBK in this run: hostname, realm and admin credentials are inherited from
      the RHBK component. ``ocp_oidc_auth_rhbk_*`` is written only for values the
      OpenShift section sets itself, so RHBK's own vars are never rewritten.
    * Existing / external Keycloak (no RHBK in this run): everything the role needs
      comes from ``openshift.oauth_rhbk``; ``vars_rhbk.yml`` / ``vault_rhbk.yml``
      are created because the OpenShift OAuth playbook loads them.
    * Saved in-cluster RHBK excluded from this run: connection still comes from
      ``openshift.oauth_rhbk``, but TLS mode, issuer, namespace, Secret name,
      verification and applicable IdM CA material are copied onto ``vars_rhbk.yml``.
      That Keycloak is not classified as external. RHBK is not added to the run.

    No Keycloak client is created or changed in either mode (the role only reads
    the client secret), so ``rhbk_client`` / ``rhbk_clients`` are not touched.
    """
    if not openshift_oidc_requested():
        return
    rhbk_vars_path = env_dir / "vars_rhbk.yml"
    rhbk_vault_path = env_dir / "vault_rhbk.yml"
    rhbk_vars = load_yaml(rhbk_vars_path)
    if not preflight_oidc.resolve_openshift_oidc_client_id(preflight):
        fail_openshift_oidc_client_missing()
    errors = preflight_oidc.validate_openshift_oauth_settings(
        preflight, selected_components, rhbk_vars
    )
    if errors:
        raise SystemExit(
            "OpenShift OIDC (openshift.oauth_rhbk) is not complete:\n"
            + preflight_oidc.format_errors(errors)
        )
    settings = preflight_oidc.resolve_openshift_oauth_settings(
        preflight, selected_components, rhbk_vars
    )
    oauth_cfg = openshift.get("oauth_rhbk") or {}
    supporting_rhbk = preflight_oidc.supporting_incluster_rhbk(
        preflight, selected_components
    )
    external = settings["mode"] == "external" and not supporting_rhbk
    rhbk_vault = load_yaml(rhbk_vault_path)
    vault_changed = False

    oidc_auth = rhbk_vars.get("openshift_oidc_auth")
    oidc_auth = dict(oidc_auth) if isinstance(oidc_auth, dict) else {}
    oidc_auth.update({
        "enabled": True,
        "openshift_oidc_idp_name": settings["idpName"],
        "keycloak_client_id": settings["clientId"],
        "openshift_oidc_mapping_method": settings["mappingMethod"],
        "openshift_oauth_resource_name": "cluster",
        "extra_scopes": settings["extraScopes"],
        "issuer": f"https://{settings['hostname']}/realms/{settings['realm']}",
        "openshift_oauth_redirect_uri": preflight_oidc.openshift_oauth_redirect_uri(
            preflight, settings["idpName"]
        ),
    })
    rhbk_vars["openshift_oidc_idp_name"] = settings["idpName"]
    rhbk_vars["openshift_oidc_client_id"] = settings["clientId"]
    rhbk_vars["openshift_oidc_auth"] = oidc_auth
    # External Keycloak must not inherit the OpenShift ingress CA as openID.ca.
    rhbk_vars["ocp_oidc_auth_keycloak_external"] = bool(external)
    components_env = rhbk_vars.get("components_env")
    if isinstance(components_env, dict) and isinstance(components_env.get("rhbk"), dict):
        components_env["rhbk"]["openshift_oidc_auth"] = copy.deepcopy(oidc_auth)
        components_env["rhbk"]["ocp_oidc_auth_keycloak_external"] = bool(external)

    # Role-native inputs, written only when the OpenShift section owns the value.
    own_values = {}
    if external or settings["hostnameExplicit"]:
        own_values["ocp_oidc_auth_rhbk_hostname"] = settings["hostname"]
    if external or settings["realmExplicit"]:
        own_values["ocp_oidc_auth_rhbk_realm"] = settings["realm"]
    if external or settings["adminUserExplicit"]:
        own_values["ocp_oidc_auth_rhbk_admin_user"] = settings["adminUser"]
    # Keycloak TLS verification is ON by default in the role. Only an explicit
    # preflight value is written; an existing explicit value (for example a
    # hand-set ``ocp_rhbk_verify_ssl: false``) is left alone, never cleared.
    # Validated strictly (preflight_oidc.parse_verify_ssl) before generation; an
    # unrecognized value never reaches this point.
    if settings["verifySslExplicit"] and settings["verifySslValid"]:
        own_values["ocp_rhbk_verify_ssl"] = settings["verifySsl"]
    if settings["adminPassword"]:
        own_values["ocp_oidc_auth_rhbk_admin_password"] = vault_ref(
            "vault_ocp_oidc_auth_rhbk_admin_password"
        )
        if rhbk_vault.get("vault_ocp_oidc_auth_rhbk_admin_password") != settings["adminPassword"]:
            rhbk_vault["vault_ocp_oidc_auth_rhbk_admin_password"] = QuotedString(
                settings["adminPassword"]
            )
            vault_changed = True
    elif rhbk_vault.pop("vault_ocp_oidc_auth_rhbk_admin_password", None) is not None:
        vault_changed = True
    for key in (
        "ocp_oidc_auth_rhbk_hostname",
        "ocp_oidc_auth_rhbk_realm",
        "ocp_oidc_auth_rhbk_admin_user",
        "ocp_oidc_auth_rhbk_admin_password",
    ):
        if key in own_values:
            rhbk_vars[key] = own_values[key]
        else:
            rhbk_vars.pop(key, None)
    if "ocp_rhbk_verify_ssl" in own_values:
        rhbk_vars["ocp_rhbk_verify_ssl"] = own_values["ocp_rhbk_verify_ssl"]
    _rhbk_cfg = (preflight.get("component_config") or {}).get("rhbk") or {}
    _rhbk_in_run = (
        "rhbk" in [str(x).strip().lower() for x in (preflight.get("components") or [])]
        or "rhbk" in [
            str(x).strip().lower()
            for x in ((preflight.get("component_apps") or {}).get("openshift") or [])
        ]
    )
    # Focused / external OAuth owns the Keycloak connection. Write the resolved
    # realm and hostname onto the RHBK keys too, so bootstrap_resolve_component
    # cannot export a registry default realm over an explicit OAuth realm.
    # When RHBK is in this run, leave RHBK's own rhbk_* values alone.
    if not _rhbk_in_run:
        rhbk_vars["ocp_oidc_auth_owns_connection"] = True
        if settings.get("realm"):
            rhbk_vars["rhbk_realm"] = settings["realm"]
            rhbk_vars["ocp_rhbk_realm"] = settings["realm"]
        if settings.get("hostname"):
            rhbk_vars["rhbk_hostname"] = settings["hostname"]
            rhbk_vars["ocp_rhbk_hostname"] = settings["hostname"]
    else:
        rhbk_vars.pop("ocp_oidc_auth_owns_connection", None)
    if isinstance(_rhbk_cfg, dict) and (_rhbk_in_run or supporting_rhbk):
        _rhbk_skip_tls = as_bool(_rhbk_cfg.get("skip_tls_verify"), False)
        rhbk_vars["rhbk_skip_tls_verify"] = _rhbk_skip_tls
        rhbk_vars["rhbk_verify_ssl"] = not _rhbk_skip_tls
        if supporting_rhbk and "ocp_rhbk_verify_ssl" not in own_values:
            rhbk_vars["ocp_rhbk_verify_ssl"] = not _rhbk_skip_tls
    if supporting_rhbk:
        apply_supporting_rhbk_tls_for_oauth(rhbk_vars, _rhbk_cfg, oauth_cfg)
    elif external:
        # Explicit external Keycloak: honor an explicit CA PEM only. Never copy
        # cluster / cert-manager / IdM material from an unrelated in-cluster RHBK.
        for stale_ca in ("idm_ca_bundle_pem",):
            rhbk_vars.pop(stale_ca, None)
        idm_block = rhbk_vars.get("idm")
        if isinstance(idm_block, dict):
            idm_block.pop("ca_bundle_pem", None)
        explicit_pem = first_ca_pem_from_mapping(oauth_cfg)
        if explicit_pem:
            rhbk_vars["ocp_oidc_auth_ca_pem"] = explicit_pem
    write_yaml(rhbk_vars_path, rhbk_vars, "0644")

    for stale_key in (
        "openshift_oidc_idp_name",
        "rhbk_client",
        "openshift_oidc_client_id",
        "rhbk_realm",
        "ocp_rhbk_realm",
        "ocp_rhbk_hostname",
        "rhbk_hostname",
        "ocp_oidc_auth_rhbk_hostname",
        "ocp_oidc_auth_rhbk_realm",
        "ocp_oidc_auth_rhbk_admin_user",
        "openshift_oidc_auth",
    ):
        if stale_key in rhbk_vault:
            rhbk_vault.pop(stale_key, None)
            vault_changed = True
    if vault_changed:
        write_yaml(rhbk_vault_path, rhbk_vault, "0600")


route_options = {
    opt
    for opt in openshift_options
    if opt
    in {
        "discover_routes_print",
        "alternate_routes",
        "discover_routes_alt",
    }
}
if route_options and "openshift" in selected_components:
    routes_vars_path = env_dir / "vars_routes.yml"
    routes_vars = load_yaml(routes_vars_path)

    discover_cfg = openshift.get("discover_routes") or {}
    scope = str(discover_cfg.get("scope") or "all").strip().lower()
    namespaces = discover_cfg.get("namespaces") or []
    if isinstance(namespaces, str):
        namespaces = [
            item.strip()
            for item in re.split(r"[\s,]+", namespaces)
            if item.strip()
        ]
    if scope == "selected_apps":
        selected_apps = (preflight.get("component_apps") or {}).get("openshift") or []
        derived = []
        for app in selected_apps:
            derived.extend(APP_ROUTE_NAMESPACES.get(str(app).lower(), []))
        namespaces = sorted(set(derived))
    elif scope != "namespaces":
        namespaces = []

    if openshift.get("api_host") is not None:
        routes_vars["api_host"] = openshift.get("api_host")
        routes_vars["host"] = openshift.get("api_host")

    routes_vars["ocp_discover_routes_namespaces"] = namespaces

    alt_cfg = openshift.get("alternate_routes") or {}
    suffix = str(alt_cfg.get("route_name_suffix") or "-alt").strip() or "-alt"
    routes_vars["alt_routes_suffix"] = suffix
    routes_vars["alt_routes_force_replace"] = as_bool(
        alt_cfg.get("force_replace"),
        False,
    )

    raw_labels = alt_cfg.get("route_labels") or {}
    label_map = {}
    if isinstance(raw_labels, list):
        for item in raw_labels:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "").strip()
            if not key:
                continue
            label_map[key] = str(item.get("value") or "")
    elif isinstance(raw_labels, dict):
        label_map = {str(k): str(v) for k, v in raw_labels.items()}

    ingress_name = str(alt_cfg.get("ingress_controller_name") or "").strip()
    if ingress_name:
        routes_vars["alt_routes_ingress_controller_name"] = ingress_name
        routes_vars["ocp_alt_routes_ingress_controller_name"] = ingress_name
    else:
        routes_vars.pop("alt_routes_ingress_controller_name", None)
        routes_vars.pop("ocp_alt_routes_ingress_controller_name", None)

    routes_vars["alt_routes_default_labels"] = label_map
    write_yaml(routes_vars_path, routes_vars, "0644")

    routes_vault_path = env_dir / "vault_routes.yml"
    routes_vault = load_yaml(routes_vault_path)
    openshift_vault_path = env_dir / "vault_openshift.yml"
    openshift_vault = load_yaml(openshift_vault_path) if openshift_vault_path.exists() else {}
    token = first_present(
        openshift.get("token"),
        openshift_vault.get("token"),
        routes_vault.get("token"),
    )
    if token is not None:
        routes_vault["token"] = token
    write_yaml(routes_vault_path, routes_vault, "0600")

aap_options = set((component_options.get("aap") or []))
if "dedicated_hub_postgres" in aap_options:
    harden_cfg = (preflight.get("component_config") or {}).get("aap_hub_harden") or {}
    aap_cfg = (preflight.get("component_config") or {}).get("aap") or {}
    harden_vars_path = env_dir / "vars_aap_hub_harden.yml"
    harden_vault_path = env_dir / "vault_aap_hub_harden.yml"
    harden_vars = load_yaml(harden_vars_path)
    harden_vault = load_yaml(harden_vault_path)
    namespace = str(
        first_present(
            harden_cfg.get("namespace"),
            aap_cfg.get("namespace"),
            "",
        )
        or ""
    ).strip()
    if namespace:
        harden_vars["ocp_aap_hub_harden_namespace"] = namespace
    harden_vars["ocp_aap_hub_harden_separate_database"] = True
    aap_name = str(harden_cfg.get("aap_name") or "").strip()
    hub_name = str(harden_cfg.get("hub_name") or "").strip()
    if aap_name:
        harden_vars["ocp_aap_hub_harden_aap_name"] = aap_name
    if hub_name:
        harden_vars["ocp_aap_hub_harden_automationhub_name"] = hub_name
    storage_class = str(
        first_present(
            harden_cfg.get("storage_class"),
            aap_cfg.get("storage"),
        )
        or ""
    ).strip()
    if storage_class:
        harden_vars["ocp_aap_hub_harden_storage_class"] = storage_class
    openshift_values = preflight.get("openshift") or {}
    api_host = first_present(
        openshift_values.get("api_host"),
        openshift_values.get("host"),
        preflight.get("api_host"),
    )
    if api_host:
        harden_vars["host"] = str(api_host)
        harden_vars["api_host"] = str(api_host)
    skip_tls = as_bool(openshift_values.get("skip_tls_verify"), True)
    harden_vars["skip_tls_verify"] = skip_tls
    harden_vars["verify_ssl"] = not skip_tls
    if openshift_values.get("token") is not None:
        harden_vault["token"] = openshift_values["token"]
    write_yaml(harden_vars_path, harden_vars, "0644")
    write_yaml(harden_vault_path, harden_vault, "0600")

for component, cfg in (preflight.get("component_config") or {}).items():
    if component not in selected_components:
        continue
    merge_component(component, cfg)

apply_openshift_oauth_rhbk()


def apply_minio_keycloak_connection():
    """Ensure MinIO OIDC has Keycloak admin connection vars without requiring RHBK.

    * RHBK in this run: hostname/realm/admin come from the RHBK component
      (already written into vars_rhbk / vault_rhbk). MinIO keeps client-specific
      fields only.
    * Existing Keycloak (no RHBK): write connection details from
      ``component_config.minio`` into ``vars_minio.yml`` / ``vault_minio.yml``
      and into ``vars_rhbk.yml`` / ``vault_rhbk.yml`` so the MinIO OIDC
      playbook (which loads both) can call ``rhbk_client`` without selecting
      the RHBK component. Does not deploy or modify the Keycloak server.
    """
    if not preflight_oidc.minio_oidc_requested(preflight, selected_components):
        return
    rhbk_vars_path = env_dir / "vars_rhbk.yml"
    rhbk_vault_path = env_dir / "vault_rhbk.yml"
    minio_vars_path = env_dir / "vars_minio.yml"
    minio_vault_path = env_dir / "vault_minio.yml"
    rhbk_vars = load_yaml(rhbk_vars_path) if rhbk_vars_path.exists() else {}
    settings = preflight_oidc.resolve_minio_keycloak_settings(
        preflight, selected_components, rhbk_vars
    )
    errors = preflight_oidc.validate_minio_keycloak_settings(
        preflight, selected_components, rhbk_vars
    )
    if errors:
        raise SystemExit(
            "MinIO OIDC Keycloak connection is not complete:\n"
            + preflight_oidc.format_errors(errors)
        )

    minio_vars = load_yaml(minio_vars_path) if minio_vars_path.exists() else {}
    minio_vault = load_yaml(minio_vault_path) if minio_vault_path.exists() else {}
    minio_vars_changed = False
    minio_vault_changed = False

    minio_vars["minio_keycloak_realm"] = settings["realm"]
    minio_vars["minio_oidc_client_id"] = settings["clientId"]
    minio_vars_changed = True
    if settings["hostname"]:
        minio_vars["minio_keycloak_hostname"] = settings["hostname"]
        minio_vars["keycloak_hostname"] = settings["hostname"]
        minio_vars["rhbk_hostname"] = settings["hostname"]
        minio_issuer = settings.get("issuer") or (
            f"https://{settings['hostname']}/realms/{settings['realm']}"
        )
        minio_discovery = settings.get("discoveryUrl") or (
            f"{minio_issuer}/.well-known/openid-configuration"
        )
        minio_vars["minio_oidc_issuer"] = minio_issuer
        # Always write a non-empty discovery URL. Role defaults used "" which
        # Ansible | default() treated as set, wiping the Secret CONFIG_URL.
        minio_vars["minio_oidc_config_url"] = minio_discovery
        minio_vars_changed = True
    if settings["adminUser"]:
        minio_vars["minio_keycloak_admin_user"] = settings["adminUser"]
        minio_vars_changed = True
    # Always write MinIO-scoped TLS flag into vars_minio.yml so it overrides any
    # shared vars_rhbk rhbk_verify_ssl from OpenShift OIDC / RHBK (playbook loads
    # vars_minio after vars_rhbk). Do not set ocp_rhbk_verify_ssl here — that is
    # OpenShift OIDC only.
    if settings["verifySslValid"]:
        minio_vars["minio_keycloak_verify_ssl"] = settings["verifySsl"]
        minio_vars["rhbk_verify_ssl"] = settings["verifySsl"]
        minio_vars_changed = True

    if settings["mode"] == "external" and settings["adminPassword"]:
        minio_vars["minio_keycloak_admin_password"] = vault_ref(
            "vault_minio_keycloak_admin_password"
        )
        minio_vault["vault_minio_keycloak_admin_password"] = QuotedString(
            settings["adminPassword"]
        )
        minio_vault_changed = True
        # Playbook also loads vault_rhbk.yml; keep rhbk_admin_* in sync so
        # rhbk_client / ocp_minio resolve the same password.
        rhbk_vault = load_yaml(rhbk_vault_path) if rhbk_vault_path.exists() else {}
        rhbk_vars["rhbk_hostname"] = settings["hostname"]
        rhbk_vars["ocp_rhbk_hostname"] = settings["hostname"]
        rhbk_vars["rhbk_realm"] = settings["realm"]
        rhbk_vars["ocp_rhbk_realm"] = settings["realm"]
        rhbk_vars["rhbk_admin_user"] = settings["adminUser"]
        rhbk_vars["ocp_rhbk_admin_user"] = settings["adminUser"]
        rhbk_vars["rhbk_admin_password"] = vault_ref("vault_rhbk_admin_password")
        rhbk_vars["ocp_rhbk_admin_password"] = vault_ref("vault_rhbk_admin_password")
        # MinIO TLS preference stays in vars_minio.yml only (loaded last by the
        # MinIO OIDC playbook). Do not clobber OpenShift OIDC's ocp_rhbk_verify_ssl.
        rhbk_vault["vault_rhbk_admin_password"] = QuotedString(settings["adminPassword"])
        rhbk_vault["rhbk_admin_password"] = QuotedString(settings["adminPassword"])
        write_yaml(rhbk_vars_path, rhbk_vars, "0644")
        write_yaml(rhbk_vault_path, rhbk_vault, "0600")
    elif settings["mode"] == "external" and settings["hostname"]:
        # Hostname/realm only (for example unmanaged client + pasted secret).
        rhbk_vars["rhbk_hostname"] = settings["hostname"]
        rhbk_vars["ocp_rhbk_hostname"] = settings["hostname"]
        rhbk_vars["rhbk_realm"] = settings["realm"]
        rhbk_vars["ocp_rhbk_realm"] = settings["realm"]
        write_yaml(rhbk_vars_path, rhbk_vars, "0644")

    if minio_vars_changed:
        write_yaml(minio_vars_path, minio_vars, "0644")
    if minio_vault_changed:
        write_yaml(minio_vault_path, minio_vault, "0600")


apply_minio_keycloak_connection()


def apply_grafana_oidc_keycloak_connection():
    """Write Grafana OIDC Keycloak connection for the grafana_oidc job.

    Saved RHBK configuration may supply hostname, realm and admin credentials
    when Grafana OIDC is configured against that Keycloak. This does not add
    RHBK to the selected component list and does not create Keycloak clients.
    """
    grafana_opts = [
        str(x).strip().lower()
        for x in ((preflight.get("component_options") or {}).get("grafana") or [])
    ]
    if "standalone" in grafana_opts:
        return
    if "oidc" not in grafana_opts and not preflight_oidc.grafana_oidc_is_enabled(preflight):
        return
    if preflight_oidc.grafana_oidc_is_explicitly_disabled(preflight):
        return
    grafana_vars_path = env_dir / "vars_grafana.yml"
    if not grafana_vars_path.exists():
        return
    settings = preflight_oidc.resolve_grafana_oidc_settings(preflight)
    grafana_vault_path = env_dir / "vault_grafana.yml"
    grafana_vars = load_yaml(grafana_vars_path)
    oidc_cfg = grafana_vars.get("oidc") if isinstance(grafana_vars.get("oidc"), dict) else {}
    oidc_cfg = copy.deepcopy(oidc_cfg)
    if settings["hostname"]:
        oidc_cfg["hostname"] = settings["hostname"]
        oidc_cfg["keycloak_hostname"] = settings["hostname"]
    if settings["realm"]:
        oidc_cfg["realm"] = settings["realm"]
    oidc_cfg["verify_ssl"] = settings["verify_ssl"]
    oidc_cfg["skip_tls_verify"] = settings["skip_tls"]
    oidc_cfg["attach_groups_scope"] = settings.get("attach_groups_scope") is True
    if settings["ca_pem"]:
        oidc_cfg["ca_pem"] = settings["ca_pem"]
    issuer_manual = settings.get("issuer_manual") is True
    if settings["derived_issuer"] and not issuer_manual:
        oidc_cfg["issuer"] = settings["derived_issuer"]
    elif settings["issuer"]:
        oidc_cfg["issuer"] = settings["issuer"]
    oidc_cfg.pop("admin_password", None)
    oidc_cfg.pop("keycloak_mode", None)
    grafana_vars["oidc"] = oidc_cfg
    grafana_vars.setdefault("components_env", {}).setdefault("grafana", {})["oidc"] = (
        copy.deepcopy(oidc_cfg)
    )
    write_yaml(grafana_vars_path, grafana_vars, "0644")

    rhbk_in_run = preflight_oidc.rhbk_selected_in_preflight(preflight)
    if rhbk_in_run:
        return
    # grafana_oidc playbook loads vars_rhbk.yml / vault_rhbk.yml even when RHBK
    # is not selected. Write the supporting connection files. Do not select RHBK.
    rhbk_vars_path = env_dir / "vars_rhbk.yml"
    rhbk_vault_path = env_dir / "vault_rhbk.yml"
    rhbk_vars = load_yaml(rhbk_vars_path)
    rhbk_vault = load_yaml(rhbk_vault_path)
    if settings["hostname"] or settings["realm"] or settings["mode"] != "manual":
        if settings["hostname"]:
            rhbk_vars["rhbk_hostname"] = settings["hostname"]
            rhbk_vars["ocp_rhbk_hostname"] = settings["hostname"]
        if settings["realm"]:
            rhbk_vars["rhbk_realm"] = settings["realm"]
            rhbk_vars["ocp_rhbk_realm"] = settings["realm"]
        if settings["admin_user"]:
            rhbk_vars["rhbk_admin_user"] = settings["admin_user"]
            rhbk_vars["ocp_rhbk_admin_user"] = settings["admin_user"]
        if settings["admin_password"]:
            rhbk_vault["vault_rhbk_admin_password"] = QuotedString(str(settings["admin_password"]))
            rhbk_vault["rhbk_admin_password"] = QuotedString(str(settings["admin_password"]))
            rhbk_vault["ocp_rhbk_admin_password"] = QuotedString(str(settings["admin_password"]))
    rhbk_vars["rhbk_skip_tls_verify"] = settings["skip_tls"]
    rhbk_vars["rhbk_verify_ssl"] = settings["verify_ssl"]
    write_yaml(rhbk_vars_path, rhbk_vars, "0644")
    write_yaml(rhbk_vault_path, rhbk_vault, "0600")


apply_grafana_oidc_keycloak_connection()
sanitize_grafana_generated_secret_files()

quay_vars_path = env_dir / "vars_quay.yml"
if quay_vars_path.exists():
    quay_vars_data = load_yaml(quay_vars_path)
    if str(quay_vars_data.get("ocp_quay_storage_backend") or "").lower() == "minio":
        quay_vault_path = env_dir / "vault_quay.yml"
        quay_vault_data = load_yaml(quay_vault_path)
        if not str(quay_vault_data.get("vault_ocp_quay_s3_secret_key") or "").strip():
            minio_vault_data = load_yaml(env_dir / "vault_minio.yml")
            minio_cfg = (preflight.get("component_config") or {}).get("minio") or {}
            copied = first_present(
                minio_cfg.get("root_password"),
                minio_vault_data.get("vault_minio_root_password"),
                minio_vault_data.get("minio_root_password"),
            )
            if copied:
                quay_vars_data["ocp_quay_s3_secret_key"] = vault_ref(
                    "vault_ocp_quay_s3_secret_key"
                )
                quay_vault_data["vault_ocp_quay_s3_secret_key"] = QuotedString(
                    str(copied)
                )
                write_yaml(quay_vars_path, quay_vars_data, "0644")
                write_yaml(quay_vault_path, quay_vault_data, "0600")

print(f"Overlayed preflight component values into {env_dir}")
