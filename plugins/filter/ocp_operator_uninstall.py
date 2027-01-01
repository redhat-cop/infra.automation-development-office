# Copyright: Contributors to the Automation Development Office project
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Planning and diagnostics for removing ACM and OpenShift Virtualization.

These filters only inspect resources that the roles already read. They never
contact the cluster and never change finalizers.
"""

from __future__ import annotations

import re

DOCUMENTATION = r"""
  name: ocp_operator_uninstall
  short_description: Plan and explain the removal of an OLM operator and its resources
  version_added: "2.1.4"
  description:
    - ocp_uninstall_apis picks a served API version for each installed CRD.
    - ocp_uninstall_found groups the resources read for those CRDs.
    - ocp_uninstall_operator finds the installed Subscription and CSV of an operator.
    - ocp_uninstall_cleanup decides which leftover operator objects can be removed.
    - ocp_uninstall_stuck explains why a resource was not removed.
    - ocp_uninstall_stale_webhooks lists webhooks whose Service no longer exists.
    - ocp_uninstall_console_patch removes console plug-in entries that no longer exist.
    - ocp_uninstall_owned_crds and ocp_uninstall_crds select empty CRDs of an operator.
    - ocp_acm_uninstall_plan and ocp_acm_uninstall_report cover the ACM hub.
    - ocp_virt_uninstall_plan covers OpenShift Virtualization.
  options: {}
"""

EXAMPLES = r"""
operator: >-
  {{ {'crds': ['hyperconvergeds.hco.kubevirt.io'], 'subscriptions': [], 'csvs': []}
     | infra.automation_development_office.ocp_uninstall_operator }}
"""

RETURN = r"""
  _value:
    description: Filter result
    type: raw
"""

OLM_LABEL = "operators.coreos.com/"
OLM_V1ALPHA1 = "operators.coreos.com/v1alpha1"
MAX_LISTED = 15


# ---------------------------------------------------------------- helpers


def _d(value):
    return value if isinstance(value, dict) else {}


def _l(value):
    return list(value) if isinstance(value, (list, tuple)) else []


def _flag(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _meta(obj):
    return _d(_d(obj).get("metadata"))


def _name(obj):
    return str(_meta(obj).get("name") or "")


def _ns(obj):
    return str(_meta(obj).get("namespace") or "")


def _labels(obj):
    return _d(_meta(obj).get("labels"))


def _annotations(obj):
    return _d(_meta(obj).get("annotations"))


def _spec(obj):
    return _d(_d(obj).get("spec"))


def _status(obj):
    return _d(_d(obj).get("status"))


def _finalizers(obj):
    return [str(f) for f in _l(_meta(obj).get("finalizers"))]


def _deleting(obj):
    return str(_meta(obj).get("deletionTimestamp") or "")


def _owners(obj):
    return [_d(o) for o in _l(_meta(obj).get("ownerReferences"))]


def _items(value):
    """Resources from a k8s_info result, a Kubernetes list, or a plain list."""
    if isinstance(value, dict):
        value = value.get("resources", value.get("items"))
    return [r for r in _l(value) if isinstance(r, dict)]


def _loop_items(results):
    """(loop item, resource) pairs from a looped k8s_info result."""
    return [(_d(r).get("item"), o) for r in _l(results) for o in _items(r)]


def _ref(obj):
    where = f"{_ns(obj)}/{_name(obj)}" if _ns(obj) else _name(obj)
    return f"{_d(obj).get('kind') or 'Resource'} {where}"


def _bullets(lines):
    lines = list(lines)
    shown = [f"  - {line}" for line in lines[:MAX_LISTED]]
    if len(lines) > MAX_LISTED:
        shown.append(f"  - and {len(lines) - MAX_LISTED} more")
    return shown


def _target(obj, api_version="", kind="", resource="", wait_only=False):
    obj = _d(obj)
    kind = kind or str(obj.get("kind") or "")
    return {
        "api_version": api_version or str(obj.get("apiVersion") or ""),
        "kind": kind,
        "name": _name(obj),
        "namespace": _ns(obj),
        "resource": resource or str(obj.get("ado_crd") or kind),
        "wait_only": wait_only,
    }


def _olm(obj, kind):
    api, resource = {
        "Subscription": (OLM_V1ALPHA1, "subscriptions.operators.coreos.com"),
        "ClusterServiceVersion": (OLM_V1ALPHA1, "clusterserviceversions.operators.coreos.com"),
        "InstallPlan": (OLM_V1ALPHA1, "installplans.operators.coreos.com"),
        "OperatorGroup": ("operators.coreos.com/v1", "operatorgroups.operators.coreos.com"),
    }[kind]
    return _target(obj, api, kind, resource)


def _oc(target):
    scope = f" -n {target['namespace']}" if target.get("namespace") else ""
    return f"{target.get('resource')} {target.get('name')}{scope}"


# ---------------------------------------------------------------- reading


def _api(crd_name, crd):
    spec = _spec(crd)
    served = [_d(v) for v in _l(spec.get("versions")) if _d(v).get("served")]
    stored = [v for v in served if v.get("storage")]
    if not served:
        return None
    version = (stored or served)[0].get("name")
    return {
        "crd": crd_name,
        "kind": str(_d(spec.get("names")).get("kind") or ""),
        "api_version": f"{spec.get('group')}/{version}",
    }


def ocp_uninstall_apis(results):
    """A served API version for every CRD that exists. Missing CRDs are left out."""
    apis = [_api(str(crd_name), crd) for crd_name, crd in _loop_items(results)]
    return [api for api in apis if api]


def _typed(obj, api):
    api = _d(api)
    return {
        **obj,
        "apiVersion": api.get("api_version", ""),
        "kind": api.get("kind", ""),
        "ado_crd": api.get("crd", ""),
    }


def ocp_uninstall_found(results):
    """Map each CRD name to its resources. CRDs that do not exist are absent."""
    return {
        _d(_d(r).get("item")).get("crd", ""): [_typed(o, r.get("item")) for o in _items(r)]
        for r in _l(results)
    }


def _found(params, crd):
    return _items(_d(_d(params).get("found")).get(crd))


# ---------------------------------------------------------------- diagnostics


def _conditions(obj):
    """Status conditions that explain a stalled deletion."""
    out = []
    for cond in map(_d, _l(_status(obj).get("conditions"))):
        kind = str(cond.get("type") or "")
        state = str(cond.get("status") or "")
        message = str(cond.get("message") or "").strip()
        reason = str(cond.get("reason") or "")
        if not message:
            continue
        text = f"{kind} {reason} {message}".lower()
        if (
            any(word in text for word in ("terminat", "delet", "uninstall", "finaliz"))
            or kind.startswith("Namespace")
            and state == "True"
            or ("degraded" in kind.lower() and state == "True")
            or (kind.lower() in ("available", "complete", "ready") and state == "False")
        ):
            out.append(f"{kind}: {message}")
    if _status(obj).get("message"):
        out.append(str(_status(obj)["message"]))
    return out


def _describe(obj):
    text = _ref(obj)
    if _deleting(obj):
        text += f" (deleting since {_deleting(obj)})"
    if _finalizers(obj):
        text += f" finalizers: {', '.join(_finalizers(obj))}"
    return text


def _unready(deployment):
    wanted = _spec(deployment).get("replicas", 1) or 0
    return (_status(deployment).get("readyReplicas") or 0) < wanted


def ocp_uninstall_stuck(params):
    """Explain why a resource is still present and what to check next."""
    params = _d(params)
    target = _d(params.get("target"))
    read = _d(params.get("read"))
    current = _items(read)
    namespace = target.get("namespace") or params.get("namespace") or ""
    where = f" in namespace {target['namespace']}" if target.get("namespace") else ""
    lines = [
        f"{target.get('kind')} {target.get('name')}{where} was not removed "
        f"after {params.get('waited', 0)} seconds."
    ]
    if current:
        obj = current[0]
        finalizers = _finalizers(obj) or [str(f) for f in _l(_spec(obj).get("finalizers"))]
        lines.append(
            "Deletion started: "
            + (_deleting(obj) or "not recorded, so another controller may have recreated it.")
        )
        lines.append(f"Remaining finalizers: {', '.join(finalizers) or 'none'}")
        if _status(obj).get("phase"):
            lines.append(f"Phase: {_status(obj)['phase']}")
        lines += [f"Condition {c}" for c in _conditions(obj)[:5]]
    else:
        lines.append(f"The resource could not be read: {read.get('msg') or 'unknown API error'}")

    related = [_typed(o, api) for api, o in _loop_items(params.get("related"))]
    related = [
        o
        for o in related
        if (_deleting(o) or _finalizers(o))
        and (o["ado_crd"], _ns(o), _name(o))
        != (target.get("resource"), target.get("namespace"), target.get("name"))
    ]
    related.sort(key=lambda o: (not _deleting(o), _ref(o)))
    if related:
        lines.append("Related resources still present:")
        lines += _bullets(_describe(o) for o in related)

    unready = [d for d in _items(params.get("deployments")) if _unready(d)]
    if unready:
        lines.append("Deployments that are not ready:")
        lines += _bullets(f"{_ns(d)}/{_name(d)}" for d in unready)

    events = [e for e in _items(params.get("events")) if e.get("type") == "Warning"]
    events.sort(key=lambda e: str(e.get("lastTimestamp") or e.get("eventTime") or ""))
    if events:
        lines.append("Recent warning events:")
        lines += _bullets(
            f"{e.get('reason')}: {str(e.get('message') or '')[:300]}" for e in events[-5:]
        )

    steps = [f"Inspect the resource: oc get {_oc(target)} -o yaml"]
    if namespace:
        steps.append(
            f"Check that the operator pods are running and read their logs: "
            f"oc get pods -n {namespace}"
        )
    if related:
        related_cmd = f"oc get {_oc(_target(related[0]))} -o yaml"
        steps.append(f"Inspect the first related resource: {related_cmd}")
    steps.append(
        str(params.get("hint") or "Resolve the condition or related resource listed above.")
    )
    steps.append("Rerun with state=absent. Resources that are already gone are skipped.")
    lines.append("ADO stopped here. It did not remove finalizers and ran no later uninstall steps.")
    lines.append("What to do:")
    lines += [f"  {number}. {step}" for number, step in enumerate(steps, 1)]
    return "\n".join(lines)


# ---------------------------------------------------------------- operator discovery


def _identity(obj):
    """(package, namespace) from the operators.coreos.com/<package>.<namespace> label."""
    for key in _labels(obj):
        if key.startswith(OLM_LABEL) and "." in key[len(OLM_LABEL) :]:
            package, namespace = key[len(OLM_LABEL) :].rsplit(".", 1)
            return package, namespace
    return "", ""


def _is_copy(csv):
    owner = _annotations(csv).get("olm.operatorNamespace")
    return bool(
        _labels(csv).get("olm.copiedFrom")
        or _annotations(csv).get("olm.copiedFrom")
        or _status(csv).get("reason") == "Copied"
        or (owner and owner != _ns(csv))
    )


def _owned_crds(csv):
    owned = _l(_d(_spec(csv).get("customresourcedefinitions")).get("owned"))
    return {str(_d(c).get("name")) for c in owned if _d(c).get("name")}


def _sub_csvs(sub):
    values = (
        _status(sub).get("installedCSV"),
        _status(sub).get("currentCSV"),
        _spec(sub).get("startingCSV"),
    )
    return {str(v) for v in values if v}


def _plan_csvs(plan):
    return {str(v) for v in _l(_spec(plan).get("clusterServiceVersionNames"))}


def _plan_subs(plan):
    return {str(o.get("name")) for o in _owners(plan) if o.get("kind") == "Subscription"}


def _csv_base(name):
    """kubevirt-hyperconverged-operator.v4.21.0 -> kubevirt-hyperconverged-operator."""
    return re.split(r"\.v?\d", str(name), maxsplit=1)[0]


def _names(values):
    return {str(v).strip() for v in _l(values) if str(v or "").strip()}


def ocp_uninstall_operator(params):
    """Find the installed operator anywhere in the cluster.

    A CSV matches when it owns one of ``crds``. Its OLM identity label and the
    CSV names recorded on Subscriptions then identify the Subscription. Known
    package and CSV names only help when that evidence is missing.
    """
    params = _d(params)
    crds = _names(params.get("crds"))
    packages = _names(params.get("packages"))
    bases = _names(params.get("csv_names")) | packages
    configured = str(params.get("namespace") or "")

    def is_known(csv_name):
        return _csv_base(csv_name) in bases

    csvs = []
    for csv in _items(params.get("csvs")):
        if _is_copy(csv):
            continue
        owned = _owned_crds(csv)
        if crds & owned or (not owned and (_identity(csv)[0] in packages or is_known(_name(csv)))):
            csvs.append(csv)
    csv_keys = {(_ns(c), _name(c)) for c in csvs}
    identities = {_identity(c) for c in csvs if _identity(c)[0]}

    def matches(sub):
        return (
            str(_spec(sub).get("name") or "") in packages
            or _identity(sub) in identities
            or any((_ns(sub), n) in csv_keys or is_known(n) for n in _sub_csvs(sub))
        )

    subs = [s for s in _items(params.get("subscriptions")) if matches(s)]
    sub_keys = {(_ns(s), _name(s)) for s in subs}
    identities |= {_identity(s) for s in subs if _identity(s)[0]}
    plans = [
        p
        for p in _items(params.get("installplans"))
        if _identity(p) in identities
        or any((_ns(p), n) in sub_keys for n in _plan_subs(p))
        or any((_ns(p), n) in csv_keys or is_known(n) for n in _plan_csvs(p))
    ]

    namespaces = sorted({_ns(o) for o in csvs + subs + plans})
    found = {_identity(o)[0] for o in csvs + subs + plans} | {
        str(_spec(s).get("name") or "") for s in subs
    }
    found.discard("")
    namespace = namespaces[0] if namespaces else configured
    # With nothing installed, leftovers are matched by the known package names.
    chosen = sorted(found or packages)
    deployments = {
        str(_d(d).get("name"))
        for c in csvs
        for d in _l(_d(_d(_spec(c).get("install")).get("spec")).get("deployments"))
        if _d(d).get("name")
    }
    groups = [str(_annotations(c).get("olm.operatorGroup") or "") for c in csvs]
    result = {
        "ok": True,
        "error": "",
        "installed": bool(namespaces),
        "namespace": namespace,
        "packages": chosen,
        "identities": [f"{p}.{namespace}" for p in chosen],
        "csv_names": sorted(bases | found | {_csv_base(_name(c)) for c in csvs}),
        "subscriptions": [_olm(s, "Subscription") for s in subs],
        "csvs": [_olm(c, "ClusterServiceVersion") for c in csvs],
        "versions": [str(_spec(c).get("version") or "") for c in csvs],
        "operator_group": next((g for g in groups if g), ""),
        "owned_crds": sorted({n for c in csvs for n in _owned_crds(c)}),
        "deployments": [
            {
                "api_version": "apps/v1",
                "kind": "Deployment",
                "name": name,
                "namespace": namespace,
                "resource": "deployments",
                "wait_only": True,
            }
            for name in sorted(deployments)
        ],
        "summary": "No installed Subscription or CSV was found for this operator.",
    }
    if len(namespaces) > 1:
        result["ok"] = False
        result["error"] = (
            f"This operator is installed in more than one namespace: {', '.join(namespaces)}. "
            "ADO removed nothing. Inspect the installations with "
            "'oc get subscriptions.operators.coreos.com,clusterserviceversions -A' "
            "and remove the one you do not need."
        )
    elif namespaces:
        sub_text = ", ".join(_name(s) for s in subs) or "already removed"
        csv_text = ", ".join(f"{_name(c)} ({_spec(c).get('version', '?')})" for c in csvs)
        result["summary"] = (
            f"Found operator {', '.join(chosen)} in namespace {namespace}. "
            f"Subscription: {sub_text}. CSV: {csv_text or 'not installed'}."
        )
    return result


def _holds_content(kind, obj):
    if _deleting(obj):
        return False
    if kind == "Pod":
        return not _owners(obj) and _status(obj).get("phase") not in ("Succeeded", "Failed")
    if kind == "Job":
        return not _owners(obj) and bool(_status(obj).get("active"))
    return True


def ocp_uninstall_cleanup(params):
    """After the Subscription and CSV are gone, choose what else to remove."""
    params = _d(params)
    operator = _d(params.get("operator"))
    namespace = str(operator.get("namespace") or "")
    bases = _names(operator.get("csv_names"))
    shared = _flag(params.get("shared_namespace"))

    others = [f"Subscription {_name(s)}" for s in _items(params.get("subscriptions"))]
    others += [f"CSV {_name(c)}" for c in _items(params.get("csvs")) if not _is_copy(c)]
    plans = [
        _olm(p, "InstallPlan")
        for p in _items(params.get("installplans"))
        if _plan_csvs(p) and all(_csv_base(n) in bases for n in _plan_csvs(p))
    ]
    group = operator.get("operator_group")
    groups = []
    if not others and not shared:
        groups = [
            _olm(g, "OperatorGroup")
            for g in _items(params.get("operatorgroups"))
            if not group or _name(g) == group
        ]

    content = list(others)
    for item, obj in _loop_items(params.get("workloads")):
        kind = str(_d(item).get("kind"))
        if _holds_content(kind, obj):
            content.append(f"{kind} {_name(obj)}")
    content += [f"credential Secret {_name(s)}" for _, s in _loop_items(params.get("secrets"))]

    notes = []
    if others:
        notes.append(
            f"Kept the OperatorGroup in {namespace} because other operators use it: "
            f"{', '.join(others)}."
        )
    delete_namespace = []
    if _items(params.get("namespace_info")) and _flag(params.get("remove_namespace")):
        if shared:
            notes.append(f"Kept namespace {namespace} because it is a shared platform namespace.")
        elif content:
            listed = ", ".join(content[:MAX_LISTED])
            more = f" and {len(content) - MAX_LISTED} more" if len(content) > MAX_LISTED else ""
            notes.append(f"Kept namespace {namespace} because it still holds: {listed}{more}.")
        else:
            delete_namespace.append(
                _target({"metadata": {"name": namespace}}, "v1", "Namespace", "namespaces")
            )
    return {
        "installplans": plans,
        "operatorgroups": groups,
        "namespaces": delete_namespace,
        "notes": notes,
    }


def _service_ref(service):
    service = _d(service)
    return (_ns_of(service), str(service.get("name") or "")) if service else ("", "")


def _ns_of(service):
    return str(service.get("namespace") or "")


def ocp_uninstall_stale_webhooks(params):
    """Webhooks and APIServices of this operator whose backing Services are all gone."""
    params = _d(params)
    names = _names(params.get("names"))
    namespaces = _names(params.get("namespaces"))
    labels = _d(params.get("labels"))
    bases = _names(params.get("csv_names"))
    services = {(_ns(s), _name(s)) for s in _items(params.get("services"))}

    def belongs(obj):
        owner = _labels(obj).get("olm.owner")
        return (
            _name(obj) in names
            or bool(labels and all(_labels(obj).get(k) == v for k, v in labels.items()))
            or bool(owner and _csv_base(owner) in bases)
        )

    def stale(refs):
        return bool(refs) and all(r[0] in namespaces and r not in services for r in refs)

    out = []
    for key, kind in (
        ("mutating", "MutatingWebhookConfiguration"),
        ("validating", "ValidatingWebhookConfiguration"),
    ):
        for hook in _items(params.get(key)):
            refs = [
                _service_ref(_d(_d(w).get("clientConfig")).get("service"))
                for w in _l(hook.get("webhooks"))
            ]
            if belongs(hook) and stale(refs):
                out.append(_target(hook, "admissionregistration.k8s.io/v1", kind, kind.lower()))
    for api in _items(params.get("apiservices")):
        if belongs(api) and stale([_service_ref(_spec(api).get("service"))]):
            out.append(_target(api, "apiregistration.k8s.io/v1", "APIService", "apiservice"))
    return out


def ocp_uninstall_console_patch(params):
    """JSON patch that drops console plug-in entries whose ConsolePlugin is gone."""
    params = _d(params)
    consoles = _items(params.get("console"))
    current = [str(p) for p in _l(_spec(consoles[0]).get("plugins"))] if consoles else []
    drop = _names(params.get("remove")) - {_name(p) for p in _items(params.get("plugins"))}
    kept = [p for p in current if p not in drop]
    if kept == current:
        return []
    return [
        {"op": "test", "path": "/spec/plugins", "value": current},
        {"op": "replace", "path": "/spec/plugins", "value": kept},
    ]


def ocp_uninstall_owned_crds(params):
    """CRDs owned by the removed CSV, or labeled by OLM for this operator."""
    params = _d(params)
    operator = _d(params.get("operator"))
    owned = _names(operator.get("owned_crds"))
    labels = {OLM_LABEL + i for i in _l(operator.get("identities"))}
    apis = [
        _api(_name(c), c)
        for c in _items(params.get("crds"))
        if _name(c) in owned or labels & set(_labels(c))
    ]
    return [api for api in apis if api]


def ocp_uninstall_crds(results):
    """Split CRDs into empty ones to delete and ones that still hold resources."""
    delete, kept = [], []
    for crd, resources in ocp_uninstall_found(results).items():
        if resources:
            kept.append(f"Kept CRD {crd} because it still holds {len(resources)} resource(s).")
        else:
            delete.append(
                _target(
                    {"metadata": {"name": crd}},
                    "apiextensions.k8s.io/v1",
                    "CustomResourceDefinition",
                    "customresourcedefinitions",
                )
            )
    return {"delete": delete, "kept": kept}


def _orphan_error(resources, operator, what):
    """A resource with finalizers cannot finish deleting when its operator is gone."""
    if _d(operator).get("csvs"):
        return ""
    held = [o for o in resources if _finalizers(o)]
    if not held:
        return ""
    return "\n".join(
        [f"The {what} operator is not installed, so these resources cannot be cleaned up:"]
        + _bullets(_describe(o) for o in held)
        + [
            "ADO removed nothing and did not remove finalizers.",
            f"Reinstall the {what} operator (Subscription and CSV) in namespace "
            f"{_d(operator).get('namespace')}, wait until the CSV is Succeeded, "
            "then rerun with state=absent.",
        ]
    )


# ---------------------------------------------------------------- ACM

MCH = "multiclusterhubs.operator.open-cluster-management.io"
MCE = "multiclusterengines.multicluster.openshift.io"
MCO = "multiclusterobservabilities.observability.open-cluster-management.io"
DISCOVERY = "discoveryconfigs.discovery.open-cluster-management.io"
AGENT_SERVICE = "agentserviceconfigs.agent-install.openshift.io"
CLUSTERS = "managedclusters.cluster.open-cluster-management.io"
CLUSTER_MANAGER = "clustermanagers.operator.open-cluster-management.io"
ADDONS = "managedclusteraddons.addon.open-cluster-management.io"
ADDON_CONFIG = "klusterletaddonconfigs.agent.open-cluster-management.io"
CLUSTER_RESOURCES = (
    "clusterdeployments.hive.openshift.io",
    "clusterpools.hive.openshift.io",
    "hostedclusters.hypershift.openshift.io",
)


def _created_by_hub(obj, hub_name, hub_namespace):
    """Same test the MultiClusterHub operator uses for the MultiClusterEngine it created."""
    labels = _labels(obj)
    return labels.get("installer.name") == hub_name and labels.get("installer.namespace") == (
        hub_namespace
    )


def ocp_acm_uninstall_plan(params):
    """Decide what an ACM uninstall removes, in dependency order."""
    params = _d(params)
    operator = _d(params.get("operator"))
    hubs = _found(params, MCH)
    engines = _found(params, MCE)
    hub = hubs[0] if hubs else {}
    engine = engines[0] if engines else {}
    hub_name = _name(hub) or str(params.get("hub_name") or "")
    hub_namespace = _ns(hub) or str(operator.get("namespace") or "")
    local_name = str(
        _spec(hub).get("localClusterName")
        or _spec(engine).get("localClusterName")
        or params.get("local_cluster")
        or "local-cluster"
    )
    engine_namespace = str(_spec(engine).get("targetNamespace") or "multicluster-engine")

    def is_local(cluster):
        return _labels(cluster).get("local-cluster") == "true" or _name(cluster) == local_name

    clusters = _found(params, CLUSTERS)
    local = [c for c in clusters if is_local(c)]
    remove_engine = _flag(params.get("remove_engine"))
    own_engines = [e for e in engines if _created_by_hub(e, hub_name, hub_namespace)]
    kept_engines = [e for e in engines if e not in own_engines or not remove_engine]
    # An engine operator that ACM did not install belongs to someone else.
    engine_subs = [
        s
        for s in _items(params.get("subscriptions"))
        if _spec(s).get("name") == "multicluster-engine"
    ]
    own_subs = [s for s in engine_subs if _created_by_hub(s, hub_name, hub_namespace)]
    foreign_engine = bool(kept_engines) or len(own_subs) < len(engine_subs)

    plan = {
        "error": "",
        "namespace": hub_namespace,
        "engine_namespace": engine_namespace,
        "local_cluster": local_name,
        "before_hub": [],
        "hub": [_target(h) for h in hubs],
        "engine": [_target(e) for e in own_engines] if remove_engine else [],
        "remove_engine_operator": bool(own_subs) and remove_engine and not foreign_engine,
        "engine_kept": foreign_engine,
        "after_engine": [],
        "policy_addon": {},
        "notes": [],
    }
    if not remove_engine:
        plan["engine"] = [_target(e, wait_only=True) for e in own_engines if _deleting(e)]
        if own_engines and not hubs and not plan["engine"]:
            plan["notes"].append(
                f"Kept {_ref(own_engines[0])} because ocp_acm_absent_cleanup_mce is false."
            )

    if not foreign_engine:
        if _flag(params.get("remove_local_cluster")):
            plan["after_engine"] += [_target(c) for c in local]
        if _flag(params.get("remove_cluster_manager")):
            plan["after_engine"] += [
                _target(m)
                for m in _found(params, CLUSTER_MANAGER)
                if _labels(m).get("backplaneconfig.name")
                or any(o.get("kind") == "MultiClusterEngine" for o in _owners(m))
            ]
    for kept in kept_engines:
        if kept not in own_engines:
            plan["notes"].append(
                f"Kept {_ref(kept)} because it was installed separately from this ACM hub."
            )

    agents = _found(params, AGENT_SERVICE)
    remove_agents = _flag(params.get("remove_agent_service")) and not foreign_engine
    touches_hub = bool(hubs or plan["engine"] or plan["after_engine"])
    blockers = [c for c in clusters if not is_local(c)]
    if not foreign_engine:
        blockers += [o for crd in CLUSTER_RESOURCES for o in _found(params, crd)]
    if touches_hub and blockers:
        plan["error"] = "\n".join(
            ["ACM cannot be uninstalled while it still manages these clusters:"]
            + _bullets(_ref(o) for o in blockers)
            + [
                "ADO removed nothing. Detach or delete these clusters in the ACM console, "
                "wait until they are gone, then rerun with state=absent.",
                f"To check: oc get {CLUSTERS}",
            ]
        )
        return plan
    if touches_hub and agents and not foreign_engine and not remove_agents:
        plan["error"] = "\n".join(
            ["ACM cannot be uninstalled while the infrastructure operator is configured:"]
            + _bullets(_ref(o) for o in agents)
            + [
                "ADO removed nothing. Deleting AgentServiceConfig also deletes its database "
                "and image storage. Delete it yourself with 'oc delete agentserviceconfig --all', "
                "or set ocp_acm_absent_remove_agent_service=true, then rerun with state=absent.",
            ]
        )
        return plan
    plan["error"] = _orphan_error(hubs, operator, "ACM")
    if not plan["error"] and plan["engine"] and "csvs" in params:
        engine_operator = ocp_uninstall_operator(
            {
                "crds": [MCE],
                "packages": ["multicluster-engine"],
                "namespace": engine_namespace,
                "csvs": params["csvs"],
            }
        )
        plan["error"] = _orphan_error(own_engines, engine_operator, "multicluster engine")
    if plan["error"]:
        return plan

    if hubs or not foreign_engine:
        before = _found(params, DISCOVERY) + (agents if remove_agents else [])
        plan["before_hub"] = [_target(o) for o in before + _found(params, MCO)]

    # Turn off the local policy add-on while its controller still runs, so the
    # add-on's own pre-delete cleanup can finish before the hub goes away.
    if hubs and not _deleting(hub) and _flag(params.get("stop_policy_addon")):
        configs = [c for c in _found(params, ADDON_CONFIG) if _ns(c) == local_name]
        addons = [
            a
            for a in _found(params, ADDONS)
            if _ns(a) == local_name and _name(a) == "config-policy-controller"
        ]
        if configs and addons and not _deleting(configs[0]):
            plan["policy_addon"] = {
                "config": _target(configs[0]),
                "enabled": _flag(_d(_spec(configs[0]).get("policyController")).get("enabled")),
                "addon": _target(addons[0], wait_only=True),
            }
    return plan


def ocp_acm_uninstall_report(params):
    """Describe what an ACM uninstall deliberately leaves in place."""
    params = _d(params)
    notes = ["External S3 buckets and their contents were not changed."]
    namespace = str(params.get("observability_namespace") or "")
    if _items(params.get("observability")):
        claims = len(_items(params.get("claims")))
        notes.append(
            f"Kept namespace {namespace} with its object storage credentials and "
            f"{claims} persistent volume claim(s). A later install reuses them."
        )
    for config in _items(params.get("monitoring")):
        text = str(_d(config.get("data")).get("config.yaml") or "")
        if re.search(r"(?m)^enableUserWorkload:\s*[\"']?true", text, re.IGNORECASE):
            notes.append(
                "User workload monitoring stays enabled. ADO does not own "
                "openshift-monitoring/cluster-monitoring-config and other workloads may use it."
            )
    notes.append("ACM custom resource definitions stay installed, as in the supported uninstall.")
    return notes


# ---------------------------------------------------------------- OpenShift Virtualization

HCO = "hyperconvergeds.hco.kubevirt.io"
VIRT_COMPONENTS = (
    "kubevirts.kubevirt.io",
    "cdis.cdi.kubevirt.io",
    "ssps.ssp.kubevirt.io",
    "networkaddonsconfigs.networkaddonsoperator.network.kubevirt.io",
    "migcontrollers.migrations.kubevirt.io",
    "aaqs.aaq.kubevirt.io",
)
VIRT_WORKLOADS = (
    "virtualmachines.kubevirt.io",
    "virtualmachineinstances.kubevirt.io",
    "virtualmachinepools.pool.kubevirt.io",
    "virtualmachinesnapshots.snapshot.kubevirt.io",
    "virtualmachinerestores.snapshot.kubevirt.io",
    "virtualmachineexports.export.kubevirt.io",
    "virtualmachineclones.clone.kubevirt.io",
    "hostpathprovisioners.hostpathprovisioner.kubevirt.io",
)
CRONS = "dataimportcrons.cdi.kubevirt.io"
VOLUMES = "datavolumes.cdi.kubevirt.io"
SOURCES = "datasources.cdi.kubevirt.io"
CRON_LABEL = "cdi.kubevirt.io/dataImportCron"
CRON_NS_LABEL = "cdi.kubevirt.io/dataImportCronNs"
PRIME_ANNOTATION = "cdi.kubevirt.io/storage.populator.pvcPrime"
MANAGED_BY = "app.kubernetes.io/managed-by"


def _by_ssp(obj):
    return _labels(obj).get(MANAGED_BY) == "ssp-operator" or str(
        _annotations(obj).get("operator-sdk/primary-resource-type") or ""
    ).startswith("SSP.")


def _by_hco(obj):
    return (
        _labels(obj).get(MANAGED_BY) == "hco-operator"
        or _labels(obj).get("app.kubernetes.io/part-of") == "hyperconverged-cluster"
        or any(o.get("kind") == "HyperConverged" for o in _owners(obj))
    )


def _is_vm_disk(obj):
    keys = list(_annotations(obj)) + list(_labels(obj))
    return _labels(obj).get("app") == "containerized-data-importer" or any(
        k.startswith(("cdi.kubevirt.io/", "kubevirt.io/")) for k in keys
    )


def ocp_virt_uninstall_plan(params):
    """Refuse when VMs or user data exist, otherwise list what to remove."""
    params = _d(params)
    operator = _d(params.get("operator"))
    hcos = _found(params, HCO)
    components = [o for crd in VIRT_COMPONENTS for o in _found(params, crd) if _by_hco(o)]
    namespace = _ns(hcos[0]) if hcos else str(operator.get("namespace") or "")
    plan = {
        "error": "",
        "namespace": namespace,
        "hco": [_target(h) for h in hcos],
        # HyperConverged removes these itself. Wait for that before removing the operator.
        "components": [_target(o, wait_only=True) for o in components],
    }
    if not (hcos or components or operator.get("installed")):
        return plan

    image_namespaces = {_name(n) for n in _items(params.get("image_namespaces")) if _by_ssp(n)}
    custom = set()
    for hco in hcos:
        spec = _spec(hco)
        templates = _l(spec.get("dataImportCronTemplates")) + _l(
            _d(spec.get("workloadSources")).get("dataImportCronTemplates")
        )
        custom |= {_name(t) for t in templates if _name(t)}

    def is_custom(name):
        return any(name == c or name.startswith(f"{c}-") for c in custom)

    crons = _found(params, CRONS)
    default_crons = {(_ns(c), _name(c)) for c in crons if _by_ssp(c) and not is_custom(_name(c))}
    user_crons = [c for c in crons if (_ns(c), _name(c)) not in default_crons]

    def is_default_image(obj):
        cron = _labels(obj).get(CRON_LABEL)
        cron_ns = _labels(obj).get(CRON_NS_LABEL) or _ns(obj)
        if cron:
            if (cron_ns, cron) in default_crons:
                return True
            # Images can outlive their cron briefly while HyperConverged is deleting.
            gone = not any((_ns(c), _name(c)) == (cron_ns, cron) for c in crons)
            return gone and cron_ns in image_namespaces and not is_custom(cron)
        return _by_ssp(obj) and _ns(obj) in image_namespaces

    volumes = [o for o in _found(params, VOLUMES) if not _deleting(o)]
    claims = [
        {**o, "kind": "PersistentVolumeClaim"}
        for o in _items(params.get("claims"))
        if not _deleting(o)
    ]
    snapshots = [
        {**o, "kind": "VolumeSnapshot"} for o in _items(params.get("snapshots")) if not _deleting(o)
    ]
    default_disks = set()
    for obj in volumes + claims:
        if is_default_image(obj):
            default_disks.add((_ns(obj), _name(obj)))
            prime = _annotations(obj).get(PRIME_ANNOTATION)
            if prime:
                default_disks.add((_ns(obj), prime))

    def is_default_disk(obj):
        key = (_ns(obj), _name(obj))
        if key in default_disks or is_default_image(obj):
            return True
        if any((_ns(obj), str(o.get("name"))) in default_disks for o in _owners(obj)):
            return True
        # Temporary CDI scratch space for a default image import.
        return key[1].endswith("-scratch") and (key[0], key[1][: -len("-scratch")]) in (
            default_disks
        )

    removed_namespaces = image_namespaces | {namespace}

    def protected(obj):
        return not is_default_disk(obj) and (_is_vm_disk(obj) or _ns(obj) in removed_namespaces)

    blockers = [o for crd in VIRT_WORKLOADS for o in _found(params, crd)]
    blockers += user_crons
    blockers += [o for o in volumes if not is_default_disk(o)]
    blockers += [o for o in _found(params, SOURCES) if not _deleting(o) and not is_default_image(o)]
    disk_names = {(_ns(o), _name(o)) for o in volumes}
    blockers += [o for o in claims if protected(o) and (_ns(o), _name(o)) not in disk_names]
    blockers += [o for o in snapshots if protected(o)]

    if blockers:
        plan["error"] = "\n".join(
            ["OpenShift Virtualization cannot be uninstalled while these resources exist:"]
            + _bullets(_ref(o) for o in blockers)
            + [
                "ADO removed nothing. It does not delete virtual machines, VM disks, "
                "snapshots, or other persistent data.",
                "Back up what you need, delete these resources, then rerun with state=absent.",
                "To check: oc get virtualmachines,virtualmachineinstances,datavolumes,pvc -A",
            ]
        )
        return plan
    plan["error"] = _orphan_error(hcos + components, operator, "OpenShift Virtualization")
    return plan


class FilterModule:
    def filters(self):
        return {
            "ocp_uninstall_apis": ocp_uninstall_apis,
            "ocp_uninstall_found": ocp_uninstall_found,
            "ocp_uninstall_stuck": ocp_uninstall_stuck,
            "ocp_uninstall_operator": ocp_uninstall_operator,
            "ocp_uninstall_cleanup": ocp_uninstall_cleanup,
            "ocp_uninstall_stale_webhooks": ocp_uninstall_stale_webhooks,
            "ocp_uninstall_console_patch": ocp_uninstall_console_patch,
            "ocp_uninstall_owned_crds": ocp_uninstall_owned_crds,
            "ocp_uninstall_crds": ocp_uninstall_crds,
            "ocp_acm_uninstall_plan": ocp_acm_uninstall_plan,
            "ocp_acm_uninstall_report": ocp_acm_uninstall_report,
            "ocp_virt_uninstall_plan": ocp_virt_uninstall_plan,
        }
