"""Run the GitLab install playbook against a simulated OLM cluster.

The real playbook and roles run. A stand-in kubernetes.core forwards k8s and
k8s_info calls to the same simulated cluster that serves the uri tasks.
"""

from __future__ import annotations

import base64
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
PLAYBOOK = "playbooks/gitlab/ado-deploy-and-configure-bootstrap.yml"
SEED = ROOT / "roles/bootstrap_generate_playbook_repo/files" / PLAYBOOK
ANSIBLE = shutil.which("ansible-playbook")
# Set ADO_EXTRA_ANSIBLE_PLAYBOOKS to a colon-separated list to also test other runtimes.
VERSIONS = [ANSIBLE] + [p for p in os.environ.get("ADO_EXTRA_ANSIBLE_PLAYBOOKS", "").split(":") if p]
pytestmark = pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")

PKG = "gitlab-operator-kubernetes"
NS = "gitlab-system"
CHARTS = {
    "3.7.0": ["10.7.0", "10.6.5"],
    "3.0.0": ["10.0.0", "9.11.4", "9.10.6"],
    "2.11.3": ["9.11.4", "9.10.6", "9.9.8"],
}
PLURALS = {"subscriptions": "Subscription", "clusterserviceversions": "ClusterServiceVersion",
           "installplans": "InstallPlan", "gitlabs": "GitLab", "secrets": "Secret",
           "deployments": "Deployment", "configmaps": "ConfigMap", "pods": "Pod", "nodes": "Node",
           "persistentvolumeclaims": "PersistentVolumeClaim", "statefulsets": "StatefulSet", "jobs": "Job"}
APP = {"root_password": "SYNTHETIC-root"}
S3 = {"gitlab_install_object_storage_endpoint": "https://s3.example.test",
      "gitlab_install_object_storage_access_key": "access",
      "gitlab_install_object_storage_secret_key": "SYNTHETIC-s3"}
ONLY = {"gitlab_install_operator_only": True}

FAKE_ACTION = '''
import json, os
from urllib import request
from ansible.plugins.action import ActionBase

class ActionModule(ActionBase):
    def run(self, tmp=None, task_vars=None):
        result = super().run(tmp, task_vars)
        body = json.dumps({"op": os.path.basename(__file__)[:-3], "args": dict(self._task.args)}, default=str)
        with request.urlopen(os.environ["FAKE_CLUSTER"] + "/_k8s", body.encode()) as response:
            result.update(json.load(response))
        return result
'''


def obj(kind, name, **rest):
    return {"kind": kind, "metadata": {"name": name, "namespace": NS, "resourceVersion": "7"}, **rest}


WORKLOADS = [("Deployment", "gitlab-webservice-default", "webservice"), ("Deployment", "gitlab-sidekiq-all-in-1-v2", "sidekiq"),
             ("StatefulSet", "gitlab-gitaly", "gitaly"), ("Job", "gitlab-migrations-abc1234", "migrations")]
ROLLED_OUT = {"replicas": 1, "updatedReplicas": 1, "availableReplicas": 1}


def workload(kind, name, app, **status):
    item = obj(kind, name, spec={"replicas": 1}, status=status or ({"succeeded": 1} if kind == "Job" else dict(ROLLED_OUT)))
    item["metadata"]["labels"] = {"app": app, "release": "gitlab"}
    return item


def postgres_settings(deployment):
    """Settings a server started from this Deployment reports."""
    shown = {"max_connections": "100", "max_locks_per_transaction": "64", "shared_buffers": "32MB",
             "work_mem": "4MB", "maintenance_work_mem": "64MB", "statement_timeout": "0"}
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    if 'run-postgresql "$@"' in container["command"][2]:
        shown.update(arg.split("=", 1) for arg in container.get("args", []) if "=" in arg)
    return shown


def storage_class(name, provisioner, default=False):
    return {"metadata": {"name": name, "annotations": {
        "storageclass.kubernetes.io/is-default-class": str(default).lower()}}, "provisioner": provisioner}


class Cluster:
    def __init__(self, catalog="certified-operators", channel="stable", extra_plan_csv="", catalog_status=200):
        self.objects, self.writes = {}, []
        self.catalog, self.channel = catalog, channel
        self.extra_plan_csv, self.catalog_status = extra_plan_csv, catalog_status
        self.version = ""
        self.pg_version = "170006"
        self.pg_pod_rejected = False
        self.s3_up = True
        self.pg_shown = {}
        self.restarts = 0
        self.logs = {}
        self.on_apply = None
        self.on_poll = None
        self.checks = []
        self.forbidden = ""
        self.storage_classes = [storage_class("block", "rbd.csi.ceph.com", default=True)]
        # An unrelated pending InstallPlan that must never be approved.
        self.put(obj("InstallPlan", "install-other", spec={"approved": False, "clusterServiceVersionNames": ["other.v1.0.0"]},
                     status={"phase": "RequiresApproval"}))

    def put(self, item):
        self.objects[(item["kind"], item["metadata"]["name"])] = item
        return item

    def get(self, kind, name):
        return self.objects.get((kind, name))

    def list(self, kind):
        return [v for (k, _), v in self.objects.items() if k == kind]

    def install(self, csv):
        self.version = csv.rsplit(".v", 1)[1]
        self.put(obj("ClusterServiceVersion", csv, spec={"version": self.version}, status={"phase": "Succeeded"}))
        self.put(obj("Deployment", "gitlab-controller-manager", status={"replicas": 1, "availableReplicas": 1}))

    def subscribe(self, sub):
        spec = sub["spec"]
        csv = spec.get("startingCSV") or f"{PKG}.v3.7.0"
        targets = [csv] + ([self.extra_plan_csv] if self.extra_plan_csv else [])
        plan = obj("InstallPlan", "install-gitlab",
                   spec={"approved": False, "clusterServiceVersionNames": targets},
                   status={"phase": "RequiresApproval", "plan": [
                       {"status": "Created", "resource": {"kind": "CustomResourceDefinition", "name": "gitlabs.apps.gitlab.com"}},
                       {"status": "Created", "resource": {"kind": "ClusterServiceVersion", "name": csv}}]})
        plan["metadata"]["ownerReferences"] = [{"kind": "Subscription", "name": sub["metadata"]["name"]}]
        self.put(plan)
        sub["status"] = {"currentCSV": csv, "installPlanRef": {"name": "install-gitlab"}}
        self.put(sub)
        if spec.get("installPlanApproval") == "Automatic":
            self.approve()

    def approve(self):
        plan = self.get("InstallPlan", "install-gitlab")
        plan["spec"]["approved"] = True
        plan["status"]["phase"] = "Complete"
        csv = plan["spec"]["clusterServiceVersionNames"][0]
        self.list("Subscription")[0]["status"]["installedCSV"] = csv
        self.install(csv)

    def existing(self, version="2.11.3"):
        sub = obj("Subscription", "customer-gitlab", spec={
            "name": PKG, "source": self.catalog, "channel": self.channel,
            "installPlanApproval": "Automatic", "startingCSV": f"{PKG}.v{version}"})
        self.subscribe(sub)
        return copy.deepcopy(sub)

    def leave_unfinished(self):
        """Turn the installed GitLab into one stuck before its application started."""
        cr = self.get("GitLab", "gitlab")
        for kind, name, _ in WORKLOADS:
            self.objects.pop((kind, name), None)
        cr["status"] = {"phase": "Preparing", "conditions": [{"type": "Available", "status": "False"}]}
        cr["metadata"]["creationTimestamp"] = "2026-01-01T10:05:00Z"
        self.get("PersistentVolumeClaim", "gitlab-postgresql")["metadata"]["creationTimestamp"] = "2026-01-01T10:00:00Z"
        old = "endpoint: http://gitlab-minio:9000\naws_access_key_id: old\naws_secret_access_key: old\n"
        self.get("Secret", "gitlab-object-storage")["data"]["connection"] = base64.b64encode(old.encode()).decode()
        self.put(obj("Deployment", "gitlab-minio"))
        self.put(obj("PersistentVolumeClaim", "gitlab-object-storage"))
        self.writes.clear()
        return cr

    def k8s(self, op, args):
        item = args.get("definition") or {}
        kind = item.get("kind") or args.get("kind")
        name = (item.get("metadata") or {}).get("name") or args.get("name")
        if op == "k8s_info":
            if kind == "Pod" and name:
                return {"resources": [self.get(kind, name)]}
            if kind == "Pod":
                return {"resources": [obj("Pod", "pod-0", status={"phase": "Running", "conditions": [{"type": "Ready", "status": "True"}]})]}
            return {"resources": [v for v in self.list(kind) if not name or v["metadata"]["name"] == name]}
        if args.get("state") == "absent":
            self.objects.pop((kind, name), None)
            return {"changed": True}
        if kind == "Pod" and self.pg_pod_rejected:
            return {"failed": True, "msg": "pod rejected"}
        self.writes.append((kind, name))
        if kind == "Subscription":
            self.subscribe(item)
            return {"changed": True}
        if "stringData" in item:
            item["data"] = {k: base64.b64encode(str(v).encode()).decode() for k, v in item.pop("stringData").items()}
        item["status"] = {"phase": "Running" if kind == "GitLab" else "Active", "succeeded": 1, **ROLLED_OUT}
        if kind == "GitLab":
            for spec in WORKLOADS:
                self.put(workload(*spec))
            if self.on_apply:
                self.on_apply(item)
        if kind == "Job" and not self.s3_up:
            item["status"] = {"failed": 1}
        if kind == "Pod":
            item["status"] = {"phase": "Succeeded" if self.pg_version.isdigit() else "Failed",
                              "containerStatuses": [{"state": {"terminated": {"message": self.pg_version + "\n"}}}]}
            command = item["spec"]["containers"][0]["command"][2]
            names = re.findall(r"SHOW (\w+)", command)
            if "max_connections" in names:
                self.checks.append(command)
                shown = {**postgres_settings(self.get("Deployment", "gitlab-postgresql")), **self.pg_shown}
                message = "".join(f"SHOW {n}={shown[n]}\n" for n in names)
                item["status"] = {"phase": "Succeeded", "containerStatuses": [{"state": {"terminated": {"message": message}}}]}
        return {"changed": True, "result": self.put(item)}

    def http(self, method, path, body):
        path, _, query = path.partition("?")
        parts = path.strip("/").split("/")
        if path == "/_k8s":
            return 200, self.k8s(body["op"], body["args"])
        if parts[-1] == "packagemanifests":
            entries = [{"name": f"{PKG}.v{v}", "version": v} for v in CHARTS]
            return self.catalog_status, {"items": [{"metadata": {"name": PKG}, "status": {
                "packageName": PKG, "catalogSource": self.catalog, "catalogSourceNamespace": "openshift-marketplace",
                "defaultChannel": self.channel,
                "channels": [{"name": self.channel, "currentCSV": entries[0]["name"], "entries": entries}]}}]}
        if parts[-1] == "gitlabs.apps.gitlab.com":
            schema = {"properties": {"spec": {"properties": {"chart": {}}}}}
            return 200, {"spec": {"versions": [{"name": "v1beta1", "schema": {"openAPIV3Schema": schema}}]}}
        if parts[-1] == "storageclasses":
            return 200, {"items": self.storage_classes}
        if method == "POST" and parts[-1] == "subscriptions":
            self.writes.append(("Subscription", body["metadata"]["name"]))
            self.subscribe(body)
            return 201, body
        if method == "POST" and parts[-1] == "gitlabs" and "dryRun=All" in query:
            version = body["spec"]["chart"]["version"]
            if version in CHARTS[self.version]:
                return 201, body
            return 400, {"message": f"chart version {version} not supported; please use one of the following: "
                                    + ", ".join(CHARTS[self.version])}
        if method == "PATCH" and parts[-2] == "installplans":
            self.writes.append(("Approve", parts[-1]))
            assert body["metadata"]["resourceVersion"] == "7"
            self.approve()
            return 200, self.get("InstallPlan", parts[-1])
        if method == "PATCH" and parts[-2] == "deployments":
            found = self.get("Deployment", parts[-1])
            self.writes.append(("Deployment", parts[-1]))
            self.restarts += 1
            found["spec"]["strategy"] = {"type": body["spec"]["strategy"]["type"]}
            found["spec"]["template"]["spec"]["containers"] = body["spec"]["template"]["spec"]["containers"]
            return 200, found
        if parts[-1] == "jobs" and self.on_poll:
            self.on_poll()
        if parts[-1] == "log":
            return 200, self.logs.get((parts[-2], "previous=true" in query), "")
        if parts[-1] == self.forbidden:
            return 403, {"kind": "Status", "code": 403}
        if parts[-1] in PLURALS:
            return 200, {"items": self.list(PLURALS[parts[-1]])}
        found = self.get(PLURALS.get(parts[-2]), parts[-1])
        return (200, found) if found else (404, {"kind": "Status", "code": 404})


@pytest.fixture
def cluster():
    state = Cluster()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _handle(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            status, payload = state.http(self.command, self.path, json.loads(raw) if raw else {})
            text = isinstance(payload, str)
            data = (payload if text else json.dumps(payload)).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain" if text else "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PATCH = _handle

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


def run_playbook(work, cluster, repo, env_name, extra=None, ansible=ANSIBLE, flags=()):
    if not ansible or not Path(ansible).exists():
        pytest.skip(f"{ansible} is not installed")
    base = work / "run-collections/ansible_collections"
    if not base.exists():
        (base / "infra").mkdir(parents=True)
        (base / "infra/automation_development_office").symlink_to(ROOT, target_is_directory=True)
        actions = base / "kubernetes/core/plugins/action"
        actions.mkdir(parents=True)
        for name in ("k8s", "k8s_info"):
            (actions / f"{name}.py").write_text(FAKE_ACTION)
    overrides = {"env": env_name, "state": "present", "host": cluster.url, "token": "test-token",
                 "verify_ssl": False, "gitlab_install_ready_retries": 2, "gitlab_install_ready_delay": 0,
                 "operator_install_timeout": 2, "operator_poll_interval": 1,
                 "operator_wait_retries": 2, "operator_wait_delay": 0, **(extra or {})}
    env = {**os.environ, "ANSIBLE_COLLECTIONS_PATH": str(work / "run-collections"),
           "ANSIBLE_LOCAL_TEMP": str(work / "tmp"), "ANSIBLE_HOME": str(work / "home"),
           "ANSIBLE_NOCOLOR": "1", "ANSIBLE_DEPRECATION_WARNINGS": "0", "FAKE_CLUSTER": cluster.url, "KUBECONFIG": str(work / "none"),
           "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("ANSIBLE_CONFIG", None)
    result = subprocess.run([ansible, "-i", "localhost,", "-c", "local", str(repo / PLAYBOOK),
                             "-e", json.dumps(overrides), *flags],
                            cwd=work, env=env, text=True, capture_output=True, timeout=240, check=False)
    return result.returncode, result.stdout + result.stderr


@pytest.fixture
def run(tmp_path, cluster):
    repo = tmp_path / "repo"
    (repo / PLAYBOOK).parent.mkdir(parents=True)
    shutil.copy(SEED, repo / PLAYBOOK)
    group = repo / "group_vars/all/test"
    group.mkdir(parents=True)
    (group / "infra_config_vars.yml").write_text("app_domain: apps.example.test\n")
    (group / "vault_openshift.yml").write_text("{}\n")

    def _run(values, ansible=ANSIBLE, flags=()):
        values = dict(values)
        (group / "vault_gitlab.yml").write_text(yaml.safe_dump({"gitlab_install_root_password": values.pop("root_password", "")}))
        (group / "vars_gitlab.yml").write_text(yaml.safe_dump(values))
        return run_playbook(tmp_path, cluster, repo, "test", ansible=ansible, flags=flags)
    return _run


def pin(version):
    return {"gitlab_install_operator_requested_version": version}


def kinds(cluster):
    return {kind for kind, _ in cluster.writes}


def chart(cluster):
    return cluster.get("GitLab", "gitlab")["spec"]["chart"]


@pytest.mark.parametrize("ansible", VERSIONS)
def test_pinned_operator_and_independent_chart9(run, cluster, ansible):
    code, out = run({**APP, **S3, **pin("3.0.0"), "gitlab_install_chart_version": "9.11.4"}, ansible)
    assert code == 0, out
    spec = cluster.get("Subscription", f"{PKG}-sub")["spec"]
    assert spec["startingCSV"] == f"{PKG}.v3.0.0" and spec["installPlanApproval"] == "Manual"
    assert ("Approve", "install-gitlab") in cluster.writes
    assert cluster.get("InstallPlan", "install-other")["spec"]["approved"] is False
    assert chart(cluster)["version"] == "9.11.4"
    values = chart(cluster)["values"]
    assert values["global"]["minio"] == {"enabled": False} and values["redis"] == {"install": False}
    assert "postgresql-16" in json.dumps(cluster.get("Deployment", "gitlab-postgresql"))
    assert cluster.get("Deployment", "gitlab-redis")
    assert "SYNTHETIC" not in out


@pytest.mark.parametrize("ansible", VERSIONS)
def test_operator_only_then_complete_install(run, cluster, ansible):
    code, out = run({**ONLY, **pin("3.0.0")}, ansible)
    assert code == 0, out
    assert "GitLab Operator 3.0.0 is ready" in out and "9.10.6, 9.11.4, 10.0.0" in out
    assert kinds(cluster) <= {"Namespace", "OperatorGroup", "Subscription", "Approve"}
    cluster.writes.clear()
    code, out = run({**APP, **S3, **pin("3.0.0")}, ansible)
    assert code == 0, out
    assert "Subscription" not in kinds(cluster)
    assert chart(cluster)["version"] == "10.0.0"


@pytest.mark.parametrize("ansible", VERSIONS)
def test_existing_operator_is_preserved(run, cluster, ansible):
    before = cluster.existing()
    code, out = run(ONLY, ansible)
    assert code == 0, out
    assert "Keeping the existing GitLab Operator" in out
    assert cluster.get("Subscription", "customer-gitlab") == before
    assert kinds(cluster) == {"Namespace"}
    code, out = run({**ONLY, **pin("3.7.0")}, ansible)
    assert code != 0 and "does not upgrade or downgrade" in out


@pytest.mark.parametrize("ansible", VERSIONS)
def test_unavailable_version_creates_nothing(run, cluster, ansible):
    code, out = run({**ONLY, **pin("1.0.0")}, ansible)
    assert code != 0 and "Available versions: 3.7.0, 3.0.0, 2.11.3" in out
    assert cluster.writes == []


def test_unrelated_installplan_is_not_approved(run, cluster):
    cluster.extra_plan_csv = "other.v1.0.0"
    code, out = run({**ONLY, **pin("3.0.0")})
    assert code != 0 and "ADO did not approve it" in out
    assert "Approve" not in kinds(cluster)


def test_disconnected_catalog_with_default_latest(run, cluster):
    cluster.catalog, cluster.channel = "mirror-catalog", "mirror"
    code, out = run(ONLY)
    assert code == 0, out
    spec = cluster.get("Subscription", f"{PKG}-sub")["spec"]
    assert (spec["source"], spec["channel"], spec["installPlanApproval"]) == ("mirror-catalog", "mirror", "Automatic")


def test_catalog_failure_blocks_only_explicit_versions(run, cluster):
    cluster.catalog_status = 403
    code, out = run({**ONLY, **pin("3.0.0")})
    assert code != 0 and "CatalogSources" in out
    code, out = run(ONLY)
    assert code == 0, out


@pytest.mark.parametrize("operator,expected", [("3.7.0", "10.7.0"), ("2.11.3", "9.11.4")])
def test_missing_s3_stops_before_dependencies(run, cluster, operator, expected):
    code, out = run({**APP, **pin(operator)})
    assert code != 0 and f"GitLab chart {expected}" in out and "Missing: endpoint URL" in out
    assert kinds(cluster) <= {"Namespace", "OperatorGroup", "Subscription", "Approve"}


def test_unsupported_chart_stops_before_dependencies(run, cluster):
    code, out = run({**APP, **S3, "gitlab_install_chart_version": "9.11.4"})
    assert code != 0 and "not supported by the installed operator" in out
    assert kinds(cluster) <= {"Namespace", "OperatorGroup", "Subscription"}


def test_chart10_default_install_and_rerun(run, cluster):
    code, out = run({**APP, **S3})
    assert code == 0, out
    assert chart(cluster)["version"] == "10.7.0"
    code, out = run(APP)
    assert code == 0, out
    assert "Keeping the installed GitLab object storage connection" in out
