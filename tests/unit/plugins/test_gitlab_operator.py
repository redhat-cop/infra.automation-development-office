"""GitLab operator selection, InstallPlan review, and chart 9.x dependencies."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PKG = "gitlab-operator-kubernetes"
CSV = f"{PKG}.v3.0.0"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"plugins/filter/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


op = load("gitlab_operator")
gl = load("gitlab_install")


def catalogs(*sources):
    return {"items": [{"metadata": {"name": PKG}, "status": {
        "packageName": PKG, "catalogSource": s, "catalogSourceNamespace": "openshift-marketplace",
        "defaultChannel": "stable", "channels": [{"name": "stable", "currentCSV": CSV}]}} for s in sources]}


def test_ambiguous_catalogs_need_a_choice():
    assert not op.gitlab_operator_plan({"catalogs": catalogs("a", "b")})["ok"]
    plan = op.gitlab_operator_plan({"catalogs": catalogs("a", "b"), "source": "b", "version": "v3.0.0"})
    assert (plan["action"], plan["csv"], plan["source"]) == ("pin", CSV, "b")


def test_only_ado_pinned_subscriptions_resume():
    sub = {"metadata": {"name": "s", "labels": {op.PIN_LABEL: "true"}},
           "spec": {"name": PKG, "startingCSV": CSV, "installPlanApproval": "Manual"}}
    params = {"version": "3.0.0", "subscriptions": {"items": [sub]}}
    assert op.gitlab_operator_plan(params)["resume"] is True
    sub["metadata"]["labels"] = {}
    assert op.gitlab_operator_plan(params)["action"] == "preserve"


def test_installplan_contents_are_checked():
    def plan(kind, name, owner="s"):
        return {"metadata": {"name": "p", "ownerReferences": [{"kind": "Subscription", "name": owner}]},
                "spec": {"clusterServiceVersionNames": [CSV]},
                "status": {"phase": "RequiresApproval", "plan": [
                    {"resource": {"kind": "ClusterServiceVersion", "name": CSV}},
                    {"resource": {"kind": kind, "name": name}}]}}
    check = lambda p: op.gitlab_operator_check_plan(p, CSV, "s")["state"]  # noqa: E731
    assert check(plan("CustomResourceDefinition", "gitlabs.apps.gitlab.com")) == "approve"
    assert check(plan("CustomResourceDefinition", "others.example.com")) == "reject"
    assert check(plan("Deployment", "x")) == "reject"
    assert check(plan("Service", "x", owner="other")) == "reject"


def test_chart9_dependencies():
    cr = gl.gitlab_build_cr({"hostname": "gitlab.example.test", "chart_version": "9.11.4", "chart9_external": True})
    values = cr["spec"]["chart"]["values"]
    assert "minio" not in values and values["global"]["minio"]["enabled"] is False
    assert values["global"]["appConfig"]["object_store"]["enabled"] is True
    assert gl.gitlab_chart9_dependencies({"chart_version": "9.11.4", "existing_cr": cr})["mode"] == "external"
    legacy = gl.gitlab_build_cr({"hostname": "gitlab.example.test", "chart_version": "9.11.4"})
    assert gl.gitlab_chart9_dependencies({"chart_version": "9.11.4", "existing_cr": legacy})["mode"] == "legacy"
    assert not gl.gitlab_chart9_dependencies(
        {"chart_version": "9.11.4", "existing_cr": legacy, "endpoint": "https://s3.example.test"})["ok"]
    assert not gl.gitlab_chart9_dependencies({"chart_version": "8.11.0"})["ok"]
