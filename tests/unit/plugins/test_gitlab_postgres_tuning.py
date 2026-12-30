"""Managed PostgreSQL tuning for GitLab."""

import copy
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("gl", ROOT / "plugins/filter/gitlab_install.py")
gl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gl)

PG18 = gl.POSTGRES_SUPPORT[10][3]
PG16 = gl.POSTGRES_SUPPORT[9][3]
SCRIPT = "set -e\nif [ -x /usr/bin/run-postgresql ]; then\n  exec /usr/bin/run-postgresql\nfi\nexec /usr/libexec/s2i/run\n"
DEFAULTS = {"max_connections": "400", "max_locks_per_transaction": "256", "shared_buffers": "2GB",
            "work_mem": "8MB", "maintenance_work_mem": "64MB", "statement_timeout": "60000"}


def deployment(**container):
    env = [{"name": n, "valueFrom": {"secretKeyRef": {"name": "gitlab-db-secret", "key": n}}}
           for n in ("POSTGRESQL_USER", "POSTGRESQL_PASSWORD", "POSTGRESQL_DATABASE")]
    return {"metadata": {"name": "gitlab-postgresql", "labels": {"app.kubernetes.io/name": "gitlab-postgresql"},
                         "annotations": {"ado.infra/postgres-init-revision": "4"}},
            "spec": {"replicas": 1, "template": {"spec": {"containers": [
                {"name": "postgres", "image": PG18, "command": ["/bin/bash", "-ec", SCRIPT], "env": env,
                 "resources": {}, **container}]}}}}


def container(item):
    return item["spec"]["template"]["spec"]["containers"][0]


def plan(**extra):
    return gl.gitlab_postgres_tuning({"chart_version": "10.7.0", "image": PG18, **extra})


def applied(item, result):
    item = copy.deepcopy(item)
    item["spec"]["template"]["spec"]["containers"] = result["patch"]["spec"]["template"]["spec"]["containers"]
    return item


@pytest.mark.parametrize("chart,image", [("9.0.0", PG16), ("9.4.0", PG16), ("9.11.4", PG16), ("10.0.0", PG18), ("10.7.0", PG18)])
def test_new_database_gets_documented_settings(chart, image):
    result = plan(chart_version=chart, image=image)
    assert result["action"] == "create" and result["settings"] == DEFAULTS and not result["warnings"]
    assert result["resources"] == {"requests": {"memory": "4Gi"}}
    assert result["args"][:3] == ["run-postgresql", "-c", "max_connections=400"]


@pytest.mark.parametrize("request_,limit,shared,connections", [
    ("8Gi", "", "2GB", "400"),
    ("16Gi", "16Gi", "4GB", "400"),
    ("2Gi", "8Gi", "2GB", "400"),
    ("1Gi", "8Gi", "1GB", "400"),
    ("", "8Gi", "2GB", "400"),
    ("2Gi", "2Gi", "1GB", "204"),
    ("", "1Gi", "512MB", "118"),
])
def test_memory_sizes_buffers_and_connections(request_, limit, shared, connections):
    result = plan(memory_request=request_, memory_limit=limit)
    settings = result["settings"]
    assert (settings["shared_buffers"], settings["max_connections"]) == (shared, connections)
    assert int(settings["max_locks_per_transaction"]) * int(connections) >= 100000
    assert bool(result["warnings"]) == (shared != "2GB" and shared != "4GB")


def test_warnings_follow_the_gitlab_version():
    small = {"memory_limit": "2Gi", "settings": {"statement_timeout": "10s"}}
    old = " ".join(plan(chart_version="9.0.0", image=PG16, **small)["warnings"])
    new = " ".join(plan(chart_version="9.11.4", image=PG16, **small)["warnings"])
    assert "max_connections" not in old and "statement_timeout" not in old
    assert "max_connections is 204" in new and "15000 to 60000" in new


def test_existing_database_is_updated_once():
    before = deployment()
    result = plan(deployment=before)
    assert result["action"] == "update"
    assert result["patch"]["spec"]["strategy"] == {"type": "Recreate", "rollingUpdate": None}
    after = applied(before, result)
    assert container(after)["env"] == container(before)["env"]
    assert container(after)["command"][2].count('"$@"') == 2
    assert plan(deployment=after)["action"] == "none"
    # Kubernetes rewrites quantities in canonical form.
    assert plan(deployment=after, memory_request="4096Mi")["action"] == "none"
    changed = plan(deployment=after, settings={"max_locks_per_transaction": 512})
    assert changed["action"] == "update" and changed["settings"]["max_locks_per_transaction"] == "512"


def test_existing_resources_and_manual_values_are_kept():
    item = deployment(resources={"requests": {"cpu": "1", "memory": "8Gi"}, "limits": {"memory": "16Gi"}})
    container(item)["env"].append({"name": "POSTGRESQL_MAX_CONNECTIONS", "value": "600"})
    result = plan(deployment=item)
    assert result["resources"] == container(item)["resources"]
    assert result["settings"]["shared_buffers"] == "4GB" and result["settings"]["max_connections"] == "600"
    after = applied(item, result)
    container(after)["args"] += ["-c", "log_min_duration_statement=500"]
    assert plan(deployment=after)["action"] == "none"
    assert plan(deployment=after, settings={"work_mem": "16MB"})["args"][-2:] == ["-c", "log_min_duration_statement=500"]


def test_unmanaged_databases_are_skipped():
    foreign = deployment()
    foreign["metadata"]["annotations"] = {}
    other = {"spec": {"chart": {"values": {"global": {"psql": {"host": "db.example.test"}}}}}}
    for extra in ({"provision": False}, {"provision": False, "deployment": deployment()}, {"statefulset": True},
                  {"deployment": foreign}, {"deployment": deployment(), "existing_cr": other},
                  {"deployment": deployment(image="mirror.example.test/postgresql:17.6")},
                  {"deployment": deployment(command=["postgres"])}, {"chart_version": "8.0.0"}):
        result = plan(**extra)
        assert result["ok"] and result["action"] == "skip" and not result["patch"], extra


@pytest.mark.parametrize("extra,message", [
    ({"memory_request": "lots"}, "not a memory quantity"),
    ({"memory_request": "8Gi", "memory_limit": "4Gi"}, "exceeds its limit"),
    ({"memory_limit": "512Mi"}, "at least 1Gi"),
    ({"settings": {"fsync": "off"}}, "does not support 'fsync'"),
    ({"settings": {"work_mem": "8MB; rm"}}, "not valid"),
    ({"settings": {"shared_buffers": "8GB"}}, "does not fit"),
])
def test_invalid_tuning_input(extra, message):
    result = plan(**extra)
    assert not result["ok"] and message in result["reason"]


def test_show_output_is_compared_by_value():
    shown = "\n".join(f"SHOW {k}={v}" for k, v in {**DEFAULTS, "shared_buffers": "2048MB", "statement_timeout": "1min"}.items())
    assert gl.gitlab_postgres_settings_check(shown, DEFAULTS)["ok"]
    wrong = gl.gitlab_postgres_settings_check(shown.replace("=256", "=64"), DEFAULTS)
    assert not wrong["ok"] and "max_locks_per_transaction is 64 but 256" in wrong["reason"]
    assert not gl.gitlab_postgres_settings_check("", DEFAULTS)["ok"]
