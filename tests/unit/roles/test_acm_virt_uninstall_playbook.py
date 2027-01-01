"""Install and uninstall ACM and OpenShift Virtualization on a simulated cluster.

The real playbooks and roles run. A stand-in kubernetes.core forwards calls to
a simulated cluster that enforces the upstream dependency order and holds
deleting resources until their simulated controller finishes.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SEEDS = ROOT / "roles/bootstrap_generate_playbook_repo/files"
ACM = "playbooks/acm/ado-deploy-and-configure-bootstrap.yml"
VIRT = "playbooks/ocp_virtualization/ado-deploy-bootstrap.yml"
ANSIBLE = shutil.which("ansible-playbook")
VERSIONS = [ANSIBLE] + [
    p for p in os.environ.get("ADO_EXTRA_ANSIBLE_PLAYBOOKS", "").split(":") if p
]
pytestmark = pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")

HUB, ENGINE, OBS = (
    "open-cluster-management",
    "multicluster-engine",
    "open-cluster-management-observability",
)
CNV, IMAGES = "openshift-cnv", "openshift-virtualization-os-images"
INSTALLER = {"installer.name": "multiclusterhub", "installer.namespace": HUB}
HCO_LABELS = {
    "app.kubernetes.io/managed-by": "hco-operator",
    "app.kubernetes.io/part-of": "hyperconverged-cluster",
}
SSP_LABELS = {"app.kubernetes.io/managed-by": "ssp-operator"}
CRON_LABELS = {"cdi.kubevirt.io/dataImportCron": "rhel9-image-cron"}

ACM_CRDS = {
    "MultiClusterHub": ("multiclusterhubs.operator.open-cluster-management.io", "v1"),
    "MultiClusterEngine": ("multiclusterengines.multicluster.openshift.io", "v1"),
    "MultiClusterObservability": (
        "multiclusterobservabilities.observability.open-cluster-management.io",
        "v1beta2",
    ),
    "DiscoveryConfig": ("discoveryconfigs.discovery.open-cluster-management.io", "v1"),
    "AgentServiceConfig": ("agentserviceconfigs.agent-install.openshift.io", "v1beta1"),
    "ManagedCluster": ("managedclusters.cluster.open-cluster-management.io", "v1"),
    "ClusterManager": ("clustermanagers.operator.open-cluster-management.io", "v1"),
    "ManagedClusterAddOn": ("managedclusteraddons.addon.open-cluster-management.io", "v1beta1"),
    "KlusterletAddonConfig": ("klusterletaddonconfigs.agent.open-cluster-management.io", "v1"),
}
VIRT_OWNED = {
    "HyperConverged": ("hyperconvergeds.hco.kubevirt.io", "v1beta1"),
    "KubeVirt": ("kubevirts.kubevirt.io", "v1"),
    "CDI": ("cdis.cdi.kubevirt.io", "v1beta1"),
    "SSP": ("ssps.ssp.kubevirt.io", "v1beta3"),
}
VIRT_CRDS = {
    "VirtualMachine": ("virtualmachines.kubevirt.io", "v1"),
    "VirtualMachineInstance": ("virtualmachineinstances.kubevirt.io", "v1"),
    "VirtualMachineSnapshot": ("virtualmachinesnapshots.snapshot.kubevirt.io", "v1beta1"),
    "DataImportCron": ("dataimportcrons.cdi.kubevirt.io", "v1beta1"),
    "DataVolume": ("datavolumes.cdi.kubevirt.io", "v1beta1"),
    "DataSource": ("datasources.cdi.kubevirt.io", "v1beta1"),
}
FAST = {
    "ocp_acm_uninstall_retries": 4,
    "ocp_acm_uninstall_delay": 0,
    "ocp_acm_absent_policy_addon_retries": 2,
    "ocp_acm_mch_retries": 2,
    "ocp_acm_mch_delay": 0,
    "ocp_virtualization_install_hco_delete_retries": 4,
    "ocp_virtualization_install_hco_delete_delay": 0,
    "ocp_virtualization_install_csv_retries": 2,
    "ocp_virtualization_install_csv_delay": 0,
    "ocp_virtualization_install_hco_retries": 2,
    "ocp_virtualization_install_hco_delay": 0,
    "operator_wait_retries": 2,
    "operator_wait_delay": 0,
}
OBSERVABILITY = {
    "ocp_acm_observability_enabled": True,
    "ocp_acm_observability_s3_bucket": "metrics",
    "ocp_acm_observability_s3_endpoint": "s3.example.test",
    "ocp_acm_observability_s3_access_key": "access",
    "ocp_acm_observability_s3_secret_key": "SYNTHETIC-s3",
}

FAKE_ACTION = """
import json, os
from urllib import request
from ansible.plugins.action import ActionBase

class ActionModule(ActionBase):
    _supports_check_mode = True

    def run(self, tmp=None, task_vars=None):
        result = super().run(tmp, task_vars)
        body = json.dumps({"op": os.path.basename(__file__)[:-3], "args": dict(self._task.args)}, default=str)
        with request.urlopen(os.environ["FAKE_CLUSTER"] + "/_k8s", body.encode()) as response:
            result.update(json.load(response))
        return result
"""


def obj(kind, name, ns="", labels=None, finalizers=None, owner=None, **rest):
    meta = {"name": name, "labels": dict(labels or {})}
    if ns:
        meta["namespace"] = ns
    if finalizers:
        meta["finalizers"] = list(finalizers)
    if owner:
        meta["ownerReferences"] = [{"kind": owner[0], "name": owner[1]}]
    return {"kind": kind, "metadata": meta, **rest}


def key(item):
    return (item["kind"], item["metadata"].get("namespace", ""), item["metadata"]["name"])


def merge(target, patch):
    for name, value in patch.items():
        if isinstance(value, dict) and isinstance(target.get(name), dict):
            merge(target[name], value)
        else:
            target[name] = value
    return target


def selected(item, selectors):
    labels = item["metadata"].get("labels", {})
    for selector in selectors or []:
        if selector.startswith("!"):
            if selector[1:] in labels:
                return False
        elif "=" in selector:
            name, value = selector.split("=", 1)
            if labels.get(name) != value:
                return False
        elif selector not in labels:
            return False
    return True


class Cluster:
    def __init__(self):
        self.objects, self.writes, self.violations = {}, [], []
        self.crds, self.pending, self.stuck, self.reject = {}, {}, set(), set()
        self.cleanup = {}
        self.addon_obeys = True
        self.catalog = {
            "advanced-cluster-management": (
                "advanced-cluster-management",
                "2.17.5",
                "multiclusterhub-operator",
                "acm",
            ),
            "multicluster-engine": (
                "multicluster-engine",
                "2.17.5",
                "multicluster-engine-operator",
                "mce",
            ),
            "kubevirt-hyperconverged": (
                "kubevirt-hyperconverged-operator",
                "4.22.18",
                "hco-operator",
                "virt",
            ),
            "other-operator": ("other-operator", "1.0.0", "other-operator", "other"),
        }
        self.put(obj("Console", "cluster", spec={"plugins": ["monitoring-plugin"]}))
        self.put(obj("ConsolePlugin", "monitoring-plugin"))
        self.put(obj("Namespace", "openshift-monitoring"))
        self.put(
            obj(
                "ConfigMap",
                "cluster-monitoring-config",
                "openshift-monitoring",
                data={"config.yaml": "enableUserWorkload: true\n"},
            )
        )
        self.put(obj("Namespace", "other"))
        self.put(obj("OperatorGroup", "other", "other"))
        self.subscribe(obj("Subscription", "other-sub", "other", spec={"name": "other-operator"}))
        self.put(obj("PersistentVolumeClaim", "data", "other"))
        self.put(obj("VolumeSnapshot", "backup", "other"))
        self.put(
            obj(
                "Secret",
                "creds",
                "other",
                labels={"cluster.open-cluster-management.io/type": "aws"},
            )
        )
        self.put(
            obj(
                "ValidatingWebhookConfiguration",
                "other-webhook",
                webhooks=[{"clientConfig": {"service": {"name": "gone", "namespace": "other"}}}],
            )
        )
        self.unrelated = copy.deepcopy(self.objects)

    # ---- storage
    def put(self, item):
        self.objects[key(item)] = item
        return item

    def get(self, kind, name, ns=""):
        return self.objects.get((kind, ns, name))

    def list(self, kind, ns=""):
        return [v for (k, n, _), v in self.objects.items() if k == kind and (not ns or n == ns)]

    def drop(self, *keys):
        for k in keys:
            self.objects.pop(k, None)
            self.pending.pop(k, None)

    def drop_namespace(self, ns):
        self.drop(*[k for k in self.objects if k[1] == ns or k == ("Namespace", "", ns)])

    def add_crds(self, crds, labels=None):
        for kind, (crd, version) in crds.items():
            self.crds[kind] = (crd, version)
            self.put(
                obj(
                    "CustomResourceDefinition",
                    crd,
                    labels=labels,
                    spec={
                        "group": crd.split(".", 1)[1],
                        "names": {"kind": kind},
                        "versions": [
                            {"name": "v0alpha0", "served": False, "storage": False},
                            {"name": version, "served": True, "storage": True},
                        ],
                    },
                )
            )

    def deleted(self):
        return [(w[1], w[3]) for w in self.writes if w[0] == "delete"]

    def assert_unrelated_untouched(self):
        for k, before in self.unrelated.items():
            after = self.objects.get(k)
            # kubernetes.core writes apiVersion on patched objects; content must match.
            assert after is not None and {f: v for f, v in after.items() if f != "apiVersion"} == {
                f: v for f, v in before.items() if f != "apiVersion"
            }, k
        assert not self.violations

    # ---- simulated OLM and operators
    def subscribe(self, sub, installed=True):
        _, ns, name = key(sub)
        package = sub["spec"]["name"]
        base, version, deployment, family = self.catalog[package]
        csv = f"{base}.v{version}"
        identity = {f"operators.coreos.com/{package}.{ns}": ""}
        owned = {
            "acm": {"MultiClusterHub": ACM_CRDS["MultiClusterHub"]},
            "mce": {"MultiClusterEngine": ACM_CRDS["MultiClusterEngine"]},
            "virt": VIRT_OWNED,
            "other": {"Other": ("others.example.test", "v1")},
        }[family]
        sub["metadata"]["labels"].update(identity)
        sub["status"] = {"currentCSV": csv}
        self.put(sub)
        self.put(
            obj(
                "InstallPlan",
                f"install-{name}",
                ns,
                labels=identity,
                owner=("Subscription", name),
                spec={"clusterServiceVersionNames": [csv]},
            )
        )
        if not installed:
            return sub
        sub["status"]["installedCSV"] = csv
        self.add_crds(owned, identity)
        groups = self.list("OperatorGroup", ns)
        item = self.put(
            obj(
                "ClusterServiceVersion",
                csv,
                ns,
                labels=identity,
                finalizers=["operators.coreos.com/csv-cleanup"],
                status={"phase": "Succeeded"},
                spec={
                    "version": version,
                    "customresourcedefinitions": {
                        "owned": [{"name": c} for c, _ in owned.values()]
                    },
                    "install": {"spec": {"deployments": [{"name": deployment}]}},
                },
            )
        )
        item["metadata"]["annotations"] = {"olm.operatorNamespace": ns}
        if groups:
            item["metadata"]["annotations"]["olm.operatorGroup"] = groups[0]["metadata"]["name"]
        self.put(
            obj(
                "Deployment",
                deployment,
                ns,
                owner=("ClusterServiceVersion", csv),
                spec={"replicas": 1},
                status={"replicas": 1, "availableReplicas": 1, "readyReplicas": 1},
            )
        )
        self.put(
            obj(
                "Pod",
                deployment + "-0",
                ns,
                owner=("ReplicaSet", deployment),
                status={"phase": "Running"},
            )
        )
        self.cleanup[key(item)] = lambda: self.drop(
            ("Deployment", ns, deployment), ("Pod", ns, deployment + "-0")
        )
        return sub

    def webhook(self, name, ns, service, kind="ValidatingWebhookConfiguration", labels=None):
        self.put(
            obj(
                kind,
                name,
                labels=labels,
                webhooks=[{"clientConfig": {"service": {"name": service, "namespace": ns}}}],
            )
        )

    def create_hub(self, hub):
        _, ns, name = key(hub)
        installer = {"installer.name": name, "installer.namespace": ns}
        hub["metadata"]["finalizers"] = ["finalizer.operator.open-cluster-management.io"]
        hub["status"] = {"phase": "Running"}
        self.put(hub)
        self.add_crds(ACM_CRDS)
        self.put(obj("Namespace", ENGINE))
        self.put(obj("OperatorGroup", "default", ENGINE))
        self.subscribe(
            obj(
                "Subscription",
                "multicluster-engine",
                ENGINE,
                labels=installer,
                spec={"name": "multicluster-engine"},
            )
        )
        self.create_engine(installer)
        self.put(
            obj(
                "KlusterletAddonConfig",
                "local-cluster",
                "local-cluster",
                labels=installer,
                spec={"policyController": {"enabled": True}},
            )
        )
        self.put(
            obj(
                "ManagedClusterAddOn",
                "config-policy-controller",
                "local-cluster",
                finalizers=["addon.open-cluster-management.io/addon-pre-delete"],
            )
        )
        self.put(obj("ConsolePlugin", "acm"))
        self.put(obj("ConsolePlugin", "mce"))
        self.webhook("application-webhook-validator", ns, "webhook")
        self.put(obj("Service", "webhook", ns))

        def finish():
            self.drop(("Service", ns, "webhook"))
            self.drop(
                ("ManagedClusterAddOn", "local-cluster", "config-policy-controller"),
                ("ConsolePlugin", "", "acm"),
                ("ConsolePlugin", "", "mce"),
                ("MultiClusterEngine", "", "multiclusterengine"),
            )
            self.drop_engine()
            self.drop_namespace(ENGINE)

        self.cleanup[key(hub)] = finish
        return hub

    def create_engine(self, labels):
        self.put(
            obj(
                "MultiClusterEngine",
                "multiclusterengine",
                labels=labels,
                finalizers=["finalizer.multicluster.openshift.io"],
                status={"phase": "Available"},
            )
        )
        self.put(
            obj(
                "ManagedCluster",
                "local-cluster",
                labels={"local-cluster": "true"},
                finalizers=["cluster.open-cluster-management.io/resource-cleanup"],
            )
        )
        self.put(
            obj(
                "ClusterManager",
                "cluster-manager",
                owner=("MultiClusterEngine", "multiclusterengine"),
                finalizers=["operator.open-cluster-management.io/cluster-manager-cleanup"],
            )
        )
        self.put(obj("Namespace", "local-cluster"))
        self.cleanup[("MultiClusterEngine", "", "multiclusterengine")] = self.drop_engine

    def drop_engine(self):
        self.drop(
            ("ManagedCluster", "", "local-cluster"), ("ClusterManager", "", "cluster-manager")
        )
        self.drop_namespace("local-cluster")

    def create_hco(self, hco):
        _, ns, name = key(hco)
        hco["metadata"]["finalizers"] = ["kubevirt.io/hyperconverged"]
        hco["status"] = {"conditions": [{"type": "Available", "status": "True"}]}
        self.put(hco)
        self.add_crds(VIRT_CRDS)
        parts = [
            self.put(
                obj(
                    "KubeVirt",
                    "kubevirt-" + name,
                    ns,
                    labels=HCO_LABELS,
                    owner=("HyperConverged", name),
                    finalizers=["foregroundDeleteKubeVirt"],
                )
            ),
            self.put(
                obj(
                    "CDI", "cdi-" + name, labels=HCO_LABELS, finalizers=["operator.cdi.kubevirt.io"]
                )
            ),
            self.put(
                obj(
                    "SSP",
                    "ssp-" + name,
                    ns,
                    labels=HCO_LABELS,
                    finalizers=["ssp.kubevirt.io/finalizer"],
                )
            ),
            self.put(obj("ConsolePlugin", "kubevirt-plugin")),
        ]
        self.put(obj("Namespace", IMAGES, labels=SSP_LABELS))
        self.put(obj("DataImportCron", "rhel9-image-cron", IMAGES, labels=SSP_LABELS))
        self.put(obj("DataSource", "rhel9", IMAGES, labels=CRON_LABELS))
        self.put(obj("DataSource", "win10", IMAGES, labels=SSP_LABELS))
        self.put(obj("DataVolume", "rhel9-abc", IMAGES, labels=CRON_LABELS))
        self.put(
            obj(
                "PersistentVolumeClaim",
                "rhel9-abc",
                IMAGES,
                labels={**CRON_LABELS, "app": "containerized-data-importer"},
            )
        )
        self.put(
            obj(
                "PersistentVolumeClaim",
                "rhel9-abc-scratch",
                IMAGES,
                labels={"app": "containerized-data-importer"},
            )
        )
        self.get("Console", "cluster")["spec"]["plugins"].append("kubevirt-plugin")

        def finish():
            self.drop(*[key(p) for p in parts])
            for kind, (crd, _) in VIRT_CRDS.items():
                self.crds.pop(kind, None)
                self.drop(("CustomResourceDefinition", "", crd))
            self.drop_namespace(IMAGES)

        self.cleanup[key(hco)] = finish
        return hco

    # ---- simulated API
    def check_order(self, kind, ns, name):
        def require(ok, why):
            if not ok:
                self.violations.append(f"{kind} {name}: {why}")

        if kind == "MultiClusterHub":
            require(
                not self.list("MultiClusterObservability") and not self.list("DiscoveryConfig"),
                "before children",
            )
        if kind == "MultiClusterEngine":
            require(not self.list("MultiClusterHub"), "before MultiClusterHub")
        if kind == "Subscription":
            require(
                not self.list("MultiClusterHub") and not self.list("HyperConverged"),
                "before custom resource",
            )
        if kind == "ClusterServiceVersion":
            require(
                not [
                    s
                    for s in self.list("Subscription", ns)
                    if s["status"].get("installedCSV") == name
                ],
                "before Subscription",
            )
        if kind == "Namespace":
            require(
                not self.list("ClusterServiceVersion", name)
                and not self.list("Subscription", name),
                "before operator removal",
            )

    def delete(self, k):
        item = self.objects.get(k)
        if item is None:
            return {"changed": False}
        kind, ns, name = k
        if kind in self.reject:
            return {"failed": True, "msg": "admission webhook denied the request"}
        self.writes.append(("delete", kind, ns, name))
        self.check_order(kind, ns, name)
        if item["metadata"].get("finalizers"):
            item["metadata"]["deletionTimestamp"] = "2026-01-01T00:00:00Z"
            self.pending[k] = 1
        else:
            self.finish(k)
        return {"changed": True}

    def finish(self, k):
        self.drop(k)
        if k[0] == "Namespace":
            self.drop_namespace(k[2])
        if k[0] == "CustomResourceDefinition":
            self.crds = {kind: v for kind, v in self.crds.items() if v[0] != k[2]}
        if k in self.cleanup:
            self.cleanup.pop(k)()

    def apply(self, item, state):
        item.setdefault("metadata", {}).setdefault("labels", {})
        k = key(item)
        kind = k[0]
        if "finalizers" in item["metadata"]:
            self.violations.append(f"finalizers changed on {k}")
        self.writes.append(("apply", *k))
        current = self.objects.get(k)
        if current:
            merge(current, item)
            if kind == "KlusterletAddonConfig" and self.addon_obeys:
                addon = ("ManagedClusterAddOn", k[1], "config-policy-controller")
                self.objects[addon]["metadata"]["deletionTimestamp"] = "2026-01-01T00:00:00Z"
                self.pending[addon] = 1
            return {"changed": True}
        if state == "patched":
            return {"changed": False}
        if kind == "Subscription":
            self.subscribe(item)
        elif kind == "MultiClusterHub":
            self.create_hub(item)
        elif kind == "HyperConverged":
            self.create_hco(item)
        else:
            if kind == "Namespace":
                item["status"] = {"phase": "Active"}
            if kind == "MultiClusterObservability":
                item["metadata"]["finalizers"] = [
                    "observability.open-cluster-management.io/res-cleanup"
                ]
                self.put(obj("PersistentVolumeClaim", "data-thanos-0", OBS))
            self.put(item)
        return {"changed": True}

    def k8s(self, op, args):
        item = args.get("definition") or {}
        meta = item.get("metadata") or {}
        kind = item.get("kind") or args.get("kind")
        api = item.get("apiVersion") or args.get("api_version") or "v1"
        name, ns = (
            meta.get("name") or args.get("name"),
            meta.get("namespace") or args.get("namespace") or "",
        )
        if kind in {**ACM_CRDS, **VIRT_OWNED, **VIRT_CRDS}:
            if kind not in self.crds:
                if op == "k8s_info" or args.get("state") == "absent":
                    return {"resources": [], "api_found": False, "changed": False}
                return {"failed": True, "msg": f"no API for {kind}"}
            crd, version = self.crds[kind]
            if api != f"{crd.split('.', 1)[1]}/{version}":
                return {"failed": True, "msg": f"{api} is not served"}
        if op == "k8s_info":
            k = (kind, ns, name)
            if k in self.pending and kind not in self.stuck:
                if self.pending[k] == 0:
                    self.finish(k)
                else:
                    self.pending[k] -= 1
            found = [
                v
                for v in self.list(kind, ns)
                if (not name or v["metadata"]["name"] == name)
                and selected(v, args.get("label_selectors"))
            ]
            return {"resources": found, "api_found": True}
        if op == "k8s_json_patch":
            target = self.get(kind, name, ns)
            for step in args["patch"]:
                if "finalizers" in step["path"]:
                    self.violations.append("finalizers patched")
                parent, field = target["spec"], step["path"].rsplit("/", 1)[1]
                if step["op"] == "test" and parent[field] != step["value"]:
                    return {"failed": True, "msg": "test failed"}
                parent[field] = step["value"]
            self.writes.append(("apply", kind, ns, name))
            return {"changed": True}
        if args.get("state") == "absent":
            return self.delete((kind, ns, name))
        return self.apply(item, args.get("state"))


@pytest.fixture
def cluster():
    state = Cluster()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            data = json.dumps(state.k8s(body["op"], body["args"])).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


def run_command(work, cluster, argv, cwd=None, ansible=ANSIBLE, extra=None):
    """Run an ansible-playbook command line against the simulated cluster."""
    base = work / "run-collections/ansible_collections"
    if not base.exists():
        (base / "infra").mkdir(parents=True)
        (base / "infra/automation_development_office").symlink_to(ROOT, target_is_directory=True)
        actions = base / "kubernetes/core/plugins/action"
        actions.mkdir(parents=True)
        for name in ("k8s", "k8s_info", "k8s_json_patch"):
            (actions / f"{name}.py").write_text(FAKE_ACTION)
    overrides = {
        "host": cluster.url,
        "token": "test-token",
        "verify_ssl": False,
        **FAST,
        **(extra or {}),
    }
    env = {
        **os.environ,
        "ANSIBLE_COLLECTIONS_PATH": str(work / "run-collections"),
        "ANSIBLE_LOCAL_TEMP": str(work / "tmp"),
        "ANSIBLE_HOME": str(work / "home"),
        "ANSIBLE_NOCOLOR": "1",
        "ANSIBLE_DEPRECATION_WARNINGS": "0",
        "FAKE_CLUSTER": cluster.url,
        "KUBECONFIG": str(work / "none"),
        "NO_PROXY": "127.0.0.1",
        "no_proxy": "127.0.0.1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for name in (
        "ANSIBLE_CONFIG",
        "ANSIBLE_VAULT_PASSWORD_FILE",
        "K8S_AUTH_HOST",
        "K8S_AUTH_API_KEY",
    ):
        env.pop(name, None)
    result = subprocess.run(
        [ansible, *argv, "-e", json.dumps(overrides)],
        cwd=cwd or work,
        env=env,
        text=True,
        capture_output=True,
        timeout=240,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr


def run_playbook(
    work, cluster, repo, playbook, state="absent", extra=None, ansible=ANSIBLE, flags=()
):
    argv = [
        "-i",
        "localhost,",
        "-c",
        "local",
        str(repo / playbook),
        "-e",
        "env=test",
        "-e",
        f"state={state}",
        *flags,
    ]
    return run_command(work, cluster, argv, ansible=ansible, extra=extra)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    group = root / "group_vars/all/test"
    group.mkdir(parents=True)
    for name in (
        "infra_config_vars",
        "vault_openshift",
        "vault_acm",
        "vars_acm",
        "vault_ocp_virtualization",
        "vars_ocp_virtualization",
    ):
        (group / f"{name}.yml").write_text("{}\n")
    for playbook in (ACM, VIRT):
        (root / playbook).parent.mkdir(parents=True)
        shutil.copy(SEEDS / playbook, root / playbook)
    return root


@pytest.fixture
def run(tmp_path, cluster, repo):
    def _run(playbook, state="absent", ok=True, **kwargs):
        code, out = run_playbook(tmp_path, cluster, repo, playbook, state, **kwargs)
        assert (code == 0) == ok, out[-6000:]
        return out

    return _run


def installed_acm(cluster, ns=HUB):
    cluster.put(obj("Namespace", ns))
    cluster.put(obj("OperatorGroup", "open-cluster-management", ns))
    cluster.subscribe(
        obj(
            "Subscription",
            "acm-operator-subscription",
            ns,
            spec={"name": "advanced-cluster-management"},
        )
    )
    return cluster.create_hub(obj("MultiClusterHub", "multiclusterhub", ns, spec={}))


def installed_virt(cluster, ns=CNV, package="kubevirt-hyperconverged"):
    cluster.put(obj("Namespace", ns))
    cluster.put(obj("OperatorGroup", "kubevirt-hyperconverged-group", ns))
    cluster.subscribe(obj("Subscription", "hco-operatorhub", ns, spec={"name": package}))
    return cluster.create_hco(obj("HyperConverged", "kubevirt-hyperconverged", ns, spec={}))


def kinds(cluster):
    return [kind for kind, _ in cluster.deleted()]


def leftovers(cluster):
    return sorted(k for k in cluster.objects if k not in cluster.unrelated)


# ---------------------------------------------------------------- lifecycle


@pytest.mark.parametrize("ansible", VERSIONS)
def test_acm_install_uninstall_reinstall(cluster, run, ansible):
    run(ACM, "present", extra=OBSERVABILITY, ansible=ansible)
    assert cluster.get("MultiClusterHub", "multiclusterhub", HUB)
    secret = copy.deepcopy(cluster.get("Secret", "thanos-object-storage", OBS))
    cluster.writes.clear()

    out = run(ACM, ansible=ansible)
    order = kinds(cluster)
    assert (
        order.index("MultiClusterObservability")
        < order.index("MultiClusterHub")
        < order.index("Subscription")
    )
    assert (
        order.index("Subscription")
        < order.index("ClusterServiceVersion")
        < order.index("Namespace")
    )
    assert cluster.writes[0][1] == "MultiClusterObservability"
    assert ("apply", "KlusterletAddonConfig", "local-cluster", "local-cluster") in cluster.writes
    assert "External S3 buckets and their contents were not changed" in out
    assert "User workload monitoring stays enabled" in out
    assert cluster.get("Secret", "thanos-object-storage", OBS) == secret
    assert {k[0] for k in leftovers(cluster)} == {
        "CustomResourceDefinition",
        "Namespace",
        "Secret",
        "PersistentVolumeClaim",
    }
    cluster.assert_unrelated_untouched()

    cluster.writes.clear()
    run(ACM, ansible=ansible)
    assert cluster.writes == []

    run(ACM, "present", extra=OBSERVABILITY, ansible=ansible)
    assert cluster.get("MultiClusterHub", "multiclusterhub", HUB)


@pytest.mark.parametrize("ansible", VERSIONS)
def test_virt_install_uninstall_reinstall(cluster, run, ansible):
    run(VIRT, "present", ansible=ansible)
    cluster.writes.clear()
    out = run(VIRT, ansible=ansible)
    assert "kubevirt-hyperconverged-operator.v4.22.18" in out
    assert kinds(cluster)[:3] == ["HyperConverged", "Subscription", "ClusterServiceVersion"]
    assert kinds(cluster).index("Namespace") < kinds(cluster).index("CustomResourceDefinition")
    assert leftovers(cluster) == []
    cluster.assert_unrelated_untouched()

    cluster.writes.clear()
    run(VIRT, ansible=ansible)
    assert cluster.writes == []

    run(VIRT, "present", ansible=ansible)
    assert cluster.get("HyperConverged", "kubevirt-hyperconverged", CNV)


# bootstrap_resolve_component cannot run in check mode, so check the component roles directly.
def test_check_mode_changes_nothing(cluster, tmp_path, repo):
    """Check mode reports every resource it would remove and changes nothing."""
    installed_acm(cluster)
    installed_virt(cluster)
    for role, ns in (("ocp_acm", HUB), ("ocp_virtualization_install", CNV)):
        (repo / VIRT).write_text(
            yaml.safe_dump(
                [
                    {
                        "hosts": "localhost",
                        "gather_facts": False,
                        "tasks": [
                            {
                                "name": "Remove",
                                "ansible.builtin.include_role": {
                                    "name": f"infra.automation_development_office.{role}",
                                    "public": True,
                                },
                            }
                        ],
                    }
                ]
            )
        )
        argv = [
            "-i",
            "localhost,",
            "-c",
            "local",
            str(repo / VIRT),
            "-e",
            "env=test",
            "-e",
            "state=absent",
            "-e",
            f"name_space={ns}",
            "--check",
        ]
        code, out = run_command(tmp_path, cluster, argv)
        assert code == 0 and "Check mode: would remove" in out, out[-6000:]
    assert cluster.writes == []
    assert cluster.get("MultiClusterHub", "multiclusterhub", HUB)
    assert cluster.get("HyperConverged", "kubevirt-hyperconverged", CNV)


@pytest.mark.parametrize(
    "playbook,install,ns", [(ACM, installed_acm, HUB), (VIRT, installed_virt, CNV)]
)
def test_playbooks_generated_earlier_skip_generic_removal(
    cluster, run, repo, playbook, install, ns
):
    """Earlier releases followed the component role with generic removal steps."""
    plays = yaml.safe_load((repo / playbook).read_text())
    for role in ("ocp_operator_subscription", "ocp_operatorgroups", "ocp_namespace"):
        plays[0]["tasks"].append(
            {
                "name": f"Legacy {role}",
                "when": "state == 'absent'",
                "ansible.builtin.include_role": {
                    "name": f"infra.automation_development_office.{role}"
                },
            }
        )
    (repo / playbook).write_text(yaml.safe_dump(plays))
    install(cluster)
    cluster.put(obj("Deployment", "customer-app", ns, spec={"replicas": 1}))
    out = run(playbook)
    assert f"Kept namespace {ns}" in out
    assert cluster.get("Deployment", "customer-app", ns)
    assert not cluster.list("ClusterServiceVersion", ns)


def test_generic_namespace_removal_still_works(cluster, run, repo):
    cluster.put(obj("Namespace", "plain"))
    plays = yaml.safe_load((repo / VIRT).read_text())
    plays[0]["tasks"] = [
        {
            "name": "Remove",
            "vars": {"ocp_namespace_name": "plain"},
            "ansible.builtin.include_role": {
                "name": "infra.automation_development_office.ocp_namespace"
            },
        }
    ]
    (repo / VIRT).write_text(yaml.safe_dump(plays))
    run(VIRT)
    assert cluster.deleted() == [("Namespace", "plain")]


# ---------------------------------------------------------------- ACM


def test_acm_dependency_order_with_discovery_and_agent_service(cluster, run):
    installed_acm(cluster)
    cluster.put(obj("DiscoveryConfig", "discovery", HUB))
    cluster.put(obj("AgentServiceConfig", "agent"))
    cluster.put(obj("MultiClusterObservability", "observability"))
    out = run(ACM, ok=False)
    assert "ocp_acm_absent_remove_agent_service=true" in out and cluster.writes == []
    run(ACM, extra={"ocp_acm_absent_remove_agent_service": True})
    assert kinds(cluster)[:4] == [
        "DiscoveryConfig",
        "AgentServiceConfig",
        "MultiClusterObservability",
        "MultiClusterHub",
    ]
    cluster.assert_unrelated_untouched()


def test_acm_refuses_while_clusters_are_managed(cluster, run):
    installed_acm(cluster)
    cluster.put(obj("ManagedCluster", "prod-east"))
    out = run(ACM, ok=False)
    assert "ManagedCluster prod-east" in out and "Detach or delete" in out
    assert cluster.writes == []


def test_acm_keeps_separately_installed_engine(cluster, run):
    hub = installed_acm(cluster)
    for item in (
        cluster.get("MultiClusterEngine", "multiclusterengine"),
        cluster.get("Subscription", "multicluster-engine", ENGINE),
    ):
        for label in INSTALLER:
            del item["metadata"]["labels"][label]
    cluster.cleanup[key(hub)] = lambda: cluster.drop(("ConsolePlugin", "", "acm"))
    out = run(ACM)
    assert "installed separately" in out
    assert cluster.get("MultiClusterEngine", "multiclusterengine")
    assert cluster.get("ManagedCluster", "local-cluster")
    assert cluster.list("ClusterServiceVersion", ENGINE)


def test_acm_keeps_namespace_with_credentials(cluster, run):
    installed_acm(cluster)
    cluster.put(
        obj(
            "Secret",
            "aws-creds",
            HUB,
            labels={"cluster.open-cluster-management.io/type": "aws"},
            data={"aws_secret_access_key": "U1lOVEhFVElD"},
        )
    )
    out = run(ACM)
    assert "credential Secret aws-creds" in out and "U1lOVEhFVElD" not in out
    assert cluster.get("Secret", "aws-creds", HUB)


def test_acm_stuck_hub_reports_diagnostics_and_resumes(cluster, run):
    hub = installed_acm(cluster)
    hub["status"]["conditions"] = [
        {
            "type": "Terminating",
            "status": "True",
            "message": "Waiting for component grc to terminate",
        }
    ]
    cluster.put(
        obj("Event", "e1", HUB, type="Warning", reason="BackOff", message="Back-off restarting")
    )
    cluster.stuck.add("MultiClusterHub")
    out = run(ACM, ok=False)
    for text in (
        "MultiClusterHub multiclusterhub in namespace open-cluster-management was not removed",
        "Remaining finalizers: finalizer.operator.open-cluster-management.io",
        "Waiting for component grc to terminate",
        "Related resources still present",
        "Back-off restarting",
        "did not remove finalizers",
        "oc get multiclusterhubs.operator.open-cluster-management.io multiclusterhub",
    ):
        assert text in out, text
    assert kinds(cluster) == ["MultiClusterHub"]
    assert not cluster.violations
    cluster.stuck.clear()
    run(ACM)
    assert not cluster.list("MultiClusterHub") and not cluster.get("Namespace", HUB)


def test_acm_stuck_policy_addon(cluster, run):
    installed_acm(cluster)
    cluster.stuck.add("ManagedClusterAddOn")
    out = run(ACM, ok=False)
    assert "addon.open-cluster-management.io/addon-pre-delete" in out
    assert cluster.get("MultiClusterHub", "multiclusterhub", HUB) and cluster.deleted() == []


def test_acm_continues_when_policy_addon_stays(cluster, run):
    installed_acm(cluster)
    cluster.addon_obeys = False
    assert "did not start deleting early" in run(ACM)
    assert not cluster.list("MultiClusterHub")


def test_acm_rejected_delete(cluster, run):
    installed_acm(cluster)
    cluster.reject.add("MultiClusterHub")
    out = run(ACM, ok=False)
    assert (
        "Could not delete MultiClusterHub multiclusterhub" in out
        and "admission webhook denied" in out
    )


def test_acm_partial_operator_only(cluster, run):
    cluster.put(obj("Namespace", HUB))
    cluster.put(obj("OperatorGroup", "open-cluster-management", HUB))
    cluster.subscribe(
        obj(
            "Subscription",
            "advanced-cluster-management-sub",
            HUB,
            spec={"name": "advanced-cluster-management"},
        ),
        installed=False,
    )
    run(ACM)
    assert leftovers(cluster) == []


def test_acm_partial_leftover_engine(cluster, run):
    hub = installed_acm(cluster)
    cluster.drop(key(hub), ("ConsolePlugin", "", "acm"), ("ConsolePlugin", "", "mce"))
    run(ACM)
    assert kinds(cluster)[:3] == ["MultiClusterEngine", "Subscription", "ClusterServiceVersion"]
    assert {k[0] for k in leftovers(cluster)} == {"CustomResourceDefinition"}
    cluster.assert_unrelated_untouched()


def test_acm_orphaned_hub_asks_for_operator(cluster, run):
    installed_acm(cluster)
    cluster.drop(
        *[
            k
            for k in cluster.objects
            if k[1] == HUB and k[0] in ("Subscription", "ClusterServiceVersion")
        ]
    )
    out = run(ACM, ok=False)
    assert "The ACM operator is not installed" in out and "Reinstall the ACM operator" in out
    assert cluster.writes == []


def test_acm_install_finishes_interrupted_uninstall(cluster, run):
    hub = installed_acm(cluster)
    hub["metadata"]["deletionTimestamp"] = "2026-01-01T00:00:00Z"
    cluster.pending[key(hub)] = 2
    out = run(ACM, "present")
    assert "ACM uninstall finished (stuck-uninstall)" in out
    assert cluster.get("MultiClusterHub", "multiclusterhub", HUB)
    assert cluster.list("ClusterServiceVersion", HUB) and not cluster.violations


@pytest.mark.parametrize("version", ["2.12.0", "2.15.3", "5.0.0"])
def test_acm_versions(cluster, run, version):
    cluster.catalog["advanced-cluster-management"] = (
        "advanced-cluster-management",
        version,
        "multiclusterhub-operator",
        "acm",
    )
    installed_acm(cluster, ns="custom-hub")
    assert f"advanced-cluster-management.v{version}" in run(ACM)
    assert not cluster.get("Namespace", "custom-hub")


# ---------------------------------------------------------------- OpenShift Virtualization


@pytest.mark.parametrize(
    "package,base,version,ns,api",
    [
        ("kubevirt-hyperconverged", "kubevirt-hyperconverged-operator", "4.16.2", CNV, "v1beta1"),
        (
            "community-kubevirt-hyperconverged",
            "kubevirt-hyperconverged-operator",
            "1.15.0",
            "kubevirt-hyperconverged",
            "v1beta1",
        ),
        ("renamed-virt-package", "renamed-virt-operator", "5.1.0", CNV, "v1"),
    ],
)
def test_virt_discovers_operator(cluster, run, monkeypatch, package, base, version, ns, api):
    monkeypatch.setitem(VIRT_OWNED, "HyperConverged", ("hyperconvergeds.hco.kubevirt.io", api))
    cluster.catalog[package] = (base, version, "hco-operator", "virt")
    installed_virt(cluster, ns=ns, package=package)
    copied = copy.deepcopy(cluster.get("ClusterServiceVersion", f"{base}.v{version}", ns))
    copied["metadata"].update(namespace="other", labels={"olm.copiedFrom": ns})
    cluster.put(copied)
    out = run(VIRT)
    assert f"Found operator {package} in namespace {ns}" in out
    assert ("ClusterServiceVersion", f"{base}.v{version}") in cluster.deleted()
    assert leftovers(cluster) == [key(copied)]
    cluster.assert_unrelated_untouched()


@pytest.mark.parametrize(
    "blocker",
    [
        obj("VirtualMachine", "web", "apps"),
        obj("VirtualMachineInstance", "web", "apps"),
        obj("VirtualMachineSnapshot", "web-snap", "apps"),
        obj("DataVolume", "web-disk", "apps"),
        obj("DataImportCron", "golden", "apps"),
        obj(
            "PersistentVolumeClaim",
            "web-disk",
            "apps",
            labels={"app": "containerized-data-importer"},
        ),
        obj("PersistentVolumeClaim", "my-image", IMAGES),
        obj("VolumeSnapshot", "web-snap", "apps", labels={"kubevirt.io/created-by": "x"}),
    ],
)
def test_virt_protects_vms_and_data(cluster, run, blocker):
    installed_virt(cluster)
    cluster.put(copy.deepcopy(blocker))
    out = run(VIRT, ok=False)
    kind, ns, name = key(blocker)
    assert f"{kind} {ns}/{name}" in out and "ADO removed nothing" in out
    assert "rhel9" not in out.split("cannot be uninstalled")[1]
    assert cluster.writes == []


def test_virt_stuck_hco(cluster, run):
    installed_virt(cluster)
    cluster.stuck.add("HyperConverged")
    out = run(VIRT, ok=False)
    assert "Remaining finalizers: kubevirt.io/hyperconverged" in out
    assert "KubeVirt openshift-cnv/kubevirt-kubevirt-hyperconverged" in out
    assert kinds(cluster) == ["HyperConverged"]


def test_virt_partial_csv_without_subscription(cluster, run):
    hco = installed_virt(cluster)
    cluster.finish(key(hco))
    cluster.drop(("Subscription", CNV, "hco-operatorhub"))
    run(VIRT)
    assert leftovers(cluster) == []


def test_virt_partial_leftover_crds_and_webhook(cluster, run):
    cluster.add_crds(VIRT_OWNED, {"operators.coreos.com/kubevirt-hyperconverged.openshift-cnv": ""})
    cluster.put(obj("CDI", "standalone"))
    cluster.webhook(
        "validate-hco.kubevirt.io-abc",
        CNV,
        "hco-webhook-service",
        labels={"olm.owner": "kubevirt-hyperconverged-operator.v4.20.0"},
    )
    out = run(VIRT)
    assert "Kept CRD cdis.cdi.kubevirt.io" in out
    assert sorted(k[2] for k in leftovers(cluster)) == ["cdis.cdi.kubevirt.io", "standalone"]


def test_virt_orphaned_hco(cluster, run):
    installed_virt(cluster)
    cluster.drop(
        *[
            k
            for k in cluster.objects
            if k[1] == CNV and k[0] in ("Subscription", "ClusterServiceVersion")
        ]
    )
    assert "Reinstall the OpenShift Virtualization operator" in run(VIRT, ok=False)
    assert cluster.writes == []


def test_virt_shared_namespace_keeps_other_operator(cluster, run):
    installed_virt(cluster)
    cluster.subscribe(obj("Subscription", "neighbor", CNV, spec={"name": "other-operator"}))
    run(VIRT)
    assert cluster.get("Subscription", "neighbor", CNV) and cluster.list("OperatorGroup", CNV)
    assert [c["metadata"]["name"] for c in cluster.list("ClusterServiceVersion", CNV)] == [
        "other-operator.v1.0.0"
    ]


def test_uninstall_code_never_edits_finalizers():
    files = list((ROOT / "roles/ocp_operator_uninstall/tasks").glob("*.yml"))
    files += list((ROOT / "roles/ocp_acm/tasks").glob("*.yml"))
    files += list((ROOT / "roles/ocp_virtualization_install/tasks").glob("*.yml"))
    for path in files:
        assert not re.search(
            r"finalizers\s*:|/metadata/finalizers|force:\s*true", path.read_text()
        ), path
