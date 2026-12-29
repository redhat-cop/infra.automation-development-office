# Copyright: Contributors to the Automation Development Office project
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""GitLab Operator selection and InstallPlan checks.

Catalog data comes only from the configured cluster's PackageManifest API.
"""

from __future__ import annotations

from typing import Any


DOCUMENTATION = r"""
  name: gitlab_operator
  short_description: Select a GitLab Operator version and check its InstallPlan
  version_added: "2.1.4"
  description:
    - Choose how to install the GitLab Operator without changing an existing one.
    - Check that an InstallPlan installs only the requested GitLab CSV.
  options: {}
"""

EXAMPLES = r"""
plan: "{{ gitlab_operator_inputs | infra.automation_development_office.gitlab_operator_plan }}"
"""

RETURN = r"""
  _value:
    description: Filter result
    type: raw
"""

PACKAGE = "gitlab-operator-kubernetes"
PIN_LABEL = "ado.infra/gitlab-operator-pin"
_AUTO = {"", "auto", "latest"}
_STEP_KINDS = {
    "ClusterServiceVersion", "CustomResourceDefinition", "ClusterRole", "ClusterRoleBinding",
    "Role", "RoleBinding", "Service", "ServiceAccount", "ConfigMap", "Secret",
}


def _d(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _l(value: Any) -> list:
    return [_d(item) for item in value] if isinstance(value, list) else []


def _t(value: Any) -> str:
    return str(value or "").strip()


def _name(item: dict) -> str:
    return _t(_d(item.get("metadata")).get("name"))


def _csv_version(csv: str) -> str:
    return csv.rsplit(".v", 1)[-1] if ".v" in csv else csv


def _matches(requested: str, csv: str, version: str = "") -> bool:
    wanted = requested[1:] if requested[:1] == "v" and requested[1:2].isdigit() else requested
    return wanted in {csv, version or _csv_version(csv)}


def _catalogs(manifests: Any, package: str) -> list[dict]:
    found = []
    for item in _l(_d(manifests).get("items")):
        status = _d(item.get("status"))
        if (_t(status.get("packageName")) or _name(item)) != package:
            continue
        channels = {}
        for channel in _l(status.get("channels")):
            entries = [(_t(e.get("name")), _t(e.get("version"))) for e in _l(channel.get("entries"))]
            head = _t(channel.get("currentCSV"))
            if head and head not in [e[0] for e in entries]:
                entries.insert(0, (head, _csv_version(head)))
            channels[_t(channel.get("name"))] = entries
        found.append({
            "source": _t(status.get("catalogSource")),
            "source_namespace": _t(status.get("catalogSourceNamespace")),
            "default_channel": _t(status.get("defaultChannel")),
            "channels": channels,
        })
    return found


def gitlab_operator_plan(params: Any) -> dict[str, Any]:
    """Return action: default, pin, preserve, or fail."""
    data = _d(params)
    package = _t(data.get("package")) or PACKAGE
    requested = _t(data.get("version"))
    auto = requested.lower() in _AUTO
    want_source = _t(data.get("source"))
    want_channel = _t(data.get("channel"))
    default_source = _t(data.get("default_source")) or "certified-operators"
    default_channel = _t(data.get("default_channel")) or "stable"
    result = {
        "ok": True, "action": "default", "reason": "", "csv": "", "subscription": "",
        "source": default_source,
        "source_namespace": _t(data.get("default_source_namespace")) or "openshift-marketplace",
        "channel": default_channel,
    }

    def done(action, reason, **extra):
        return {**result, "ok": action != "fail", "action": action, "reason": reason, **extra}

    subs = [s for s in _l(_d(data.get("subscriptions")).get("items"))
            if _t(_d(s.get("spec")).get("name")) == package]
    csvs = [c for c in _l(_d(data.get("csvs")).get("items"))
            if _name(c).startswith(package + ".")
            and "olm.copiedFrom" not in _d(_d(c.get("metadata")).get("labels"))]

    if subs or csvs:
        sub = subs[0] if subs else {}
        spec, status = _d(sub.get("spec")), _d(sub.get("status"))
        installed = _t(status.get("installedCSV")) or (_name(csvs[0]) if csvs else "")
        current = installed or _t(spec.get("startingCSV")) or _t(status.get("currentCSV"))
        keep = "ADO does not upgrade or downgrade an existing operator."
        if not auto and not (current and _matches(requested, current)):
            return done("fail", (
                f"GitLab Operator {current or 'subscription ' + _name(sub)} already exists, "
                f"but {requested} was requested. {keep} Set the operator version to Latest "
                "to keep the installed operator."
            ))
        for label, wanted, have in (("catalog", want_source, spec.get("source")),
                                    ("channel", want_channel, spec.get("channel"))):
            if sub and wanted and wanted != _t(have):
                return done("fail", (
                    f"Existing GitLab Operator subscription {_name(sub)} uses {label} {have}, "
                    f"but {wanted} was requested. {keep} Clear that setting to keep it."
                ))
        labels = _d(_d(sub.get("metadata")).get("labels"))
        if (not auto and not installed and labels.get(PIN_LABEL) == "true"
                and spec.get("installPlanApproval") == "Manual"):
            return done("pin", f"Resuming the pinned install of {current}.", csv=current,
                        subscription=_name(sub), source=_t(spec.get("source")),
                        source_namespace=_t(spec.get("sourceNamespace")),
                        channel=_t(spec.get("channel")), resume=True)
        return done("preserve", f"Keeping the existing GitLab Operator {current or _name(sub)}.",
                    csv=current, subscription=_name(sub))

    catalogs = _catalogs(data.get("catalogs"), package)
    if not catalogs:
        if auto and not want_source and not want_channel:
            return done("default", f"Installing the latest GitLab Operator from {default_source}.")
        return done("fail", (
            f"No catalog on this cluster offers {package}, or the catalogs could not be read. "
            "Check the cluster's CatalogSources, then rerun."
        ))

    sources = ", ".join(sorted(c["source"] for c in catalogs))
    by_source = {c["source"]: c for c in catalogs}
    if want_source:
        catalog = by_source.get(want_source)
        if not catalog:
            return done("fail", f"Catalog {want_source} does not offer {package}. "
                                f"Available catalogs: {sources}.")
    elif default_source in by_source:
        catalog = by_source[default_source]
    elif len(catalogs) == 1:
        catalog = catalogs[0]
    else:
        return done("fail", f"Several catalogs offer {package}: {sources}. "
                            "Choose one with gitlab_install_operator_catalog.")

    channels = catalog["channels"]
    channel = want_channel or (
        default_channel if default_channel in channels else catalog["default_channel"]
    )
    if channel not in channels:
        return done("fail", f"Catalog {catalog['source']} has no channel {channel}. "
                            f"Available channels: {', '.join(sorted(channels))}.")
    chosen = {"source": catalog["source"], "source_namespace": catalog["source_namespace"],
              "channel": channel}
    if auto:
        return done("default", f"Installing the latest GitLab Operator from "
                               f"{catalog['source']} channel {channel}.", **chosen)
    for csv, version in channels[channel]:
        if _matches(requested, csv, version):
            return done("pin", f"Installing and pinning GitLab Operator {csv} from "
                               f"{catalog['source']} channel {channel}.", csv=csv, **chosen)
    available = ", ".join(v or _csv_version(c) for c, v in channels[channel])
    return done("fail", f"GitLab Operator {requested} is not available in catalog "
                        f"{catalog['source']} channel {channel}. Available versions: {available}.")


def gitlab_operator_check_plan(plan: Any, csv: Any, subscription: Any = "") -> dict[str, Any]:
    """Check that an InstallPlan installs only the requested GitLab CSV."""
    item = _d(plan)
    spec, status = _d(item.get("spec")), _d(item.get("status"))
    name, csv = _name(item), _t(csv)

    def out(state, reason):
        return {"state": state, "name": name, "reason": reason}

    if not name:
        return out("wait", "Waiting for the InstallPlan.")
    targets = [_t(t) for t in spec.get("clusterServiceVersionNames") or []]
    if targets != [csv]:
        return out("reject", f"InstallPlan {name} targets {', '.join(targets) or 'nothing'} "
                             f"instead of only {csv}. ADO did not approve it.")
    owners = [_t(o.get("name")) for o in _l(_d(item.get("metadata")).get("ownerReferences"))
              if o.get("kind") == "Subscription"]
    if _t(subscription) and owners and owners != [_t(subscription)]:
        return out("reject", f"InstallPlan {name} belongs to {', '.join(owners)}. "
                             "ADO did not approve it.")
    phase = _t(status.get("phase"))
    if phase == "Failed":
        return out("reject", f"InstallPlan {name} failed. Inspect it with oc describe installplan.")
    if spec.get("approved") is True:
        return out("approved", f"InstallPlan {name} is already approved.")
    steps = _l(status.get("plan"))
    if phase != "RequiresApproval" or not steps:
        return out("wait", f"Waiting for InstallPlan {name} to be ready for approval.")
    seen_csv = False
    for step in steps:
        resource = _d(step.get("resource"))
        kind, res_name = _t(resource.get("kind")), _t(resource.get("name"))
        if kind == "ClusterServiceVersion":
            seen_csv = seen_csv or res_name == csv
        if (kind not in _STEP_KINDS
                or (kind == "ClusterServiceVersion" and res_name != csv)
                or (kind == "CustomResourceDefinition" and not res_name.endswith(".gitlab.com"))
                or _t(step.get("status")) == "Unknown"):
            return out("reject", f"InstallPlan {name} contains unexpected {kind} {res_name}. "
                                 "ADO did not approve it.")
    if not seen_csv:
        return out("reject", f"InstallPlan {name} does not list {csv}. ADO did not approve it.")
    return out("approve", f"InstallPlan {name} installs only {csv}.")


class FilterModule:
    def filters(self):
        return {
            "gitlab_operator_plan": gitlab_operator_plan,
            "gitlab_operator_check_plan": gitlab_operator_check_plan,
        }
