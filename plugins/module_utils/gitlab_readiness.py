# -*- coding: utf-8 -*-

# Copyright: Contributors to the infra.automation_development_office collection
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Decide whether a GitLab installation is ready, and explain migration failures.

These helpers only inspect Kubernetes objects that the caller has read.
"""

from __future__ import absolute_import, division, print_function


__metaclass__ = type

import json
import re
import time
from urllib.parse import urlencode


def _text(value):
    return str(value or "").strip()


def _as_dict(value):
    return value if isinstance(value, dict) else {}


def _number(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _flag(value, default=False):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def gitlab_rollout_complete(workload):
    """True when every replica of a Deployment or StatefulSet is updated and available."""
    item = _as_dict(workload)
    spec, status = _as_dict(item.get("spec")), _as_dict(item.get("status"))
    wanted = _number(spec.get("replicas"), 1)
    ready = _number(status.get("availableReplicas", status.get("readyReplicas")))
    return (bool(item)
            and _number(status.get("observedGeneration")) >= _number(_as_dict(item.get("metadata")).get("generation"))
            and _number(status.get("updatedReplicas")) == wanted
            and _number(status.get("replicas")) == wanted
            and ready == wanted)


# Workloads that must exist, with the chart value that can disable them.
GITLAB_REQUIRED_WORKLOADS = {
    "webservice": ("gitlab", "webservice"),
    "sidekiq": ("gitlab", "sidekiq"),
    "gitaly": ("global", "gitaly"),
}
# Workloads that must be ready when the operator created them.
GITLAB_CHECKED_WORKLOADS = (*GITLAB_REQUIRED_WORKLOADS, "gitlab-shell", "toolbox", "registry")


def _meta(item):
    return _as_dict(_as_dict(item).get("metadata"))


def _labels(item):
    return _as_dict(_meta(item).get("labels"))


def _conditions(item):
    return {_text(_as_dict(c).get("type")): _as_dict(c)
            for c in _as_dict(_as_dict(item).get("status")).get("conditions") or []
            if _text(_as_dict(c).get("status")) == "True"}


def _newest(items):
    return sorted(items, key=lambda i: (_text(_meta(i).get("creationTimestamp")), _text(_meta(i).get("name"))))


def gitlab_migration_status(cr, jobs, pods, max_failures=3):
    """Classify the migration Job of the current GitLab generation.

    state: "missing", "active", "retrying", "failed", or "succeeded".
    "failed" also covers a Job that keeps retrying after max_failures failed attempts.
    """
    meta = _meta(cr)
    release = _text(meta.get("name")) or "gitlab"
    found = [j for j in jobs or [] if _labels(j).get("app") == "migrations"
             and _labels(j).get("release", release) == release and not _meta(j).get("deletionTimestamp")]
    result = {"state": "missing", "job": "", "attempts": 0, "final": False, "detail": "",
              "pod": "", "container": "", "previous": False, "summary": "The migration Job has not started."}
    uid, generation = _text(meta.get("uid")), _number(meta.get("generation"))
    if uid and generation:
        # The operator appends the last 5 characters of "<uid>-<generation>" to the Job name.
        # Jobs left from an earlier generation are ignored.
        earlier = {f"{uid}-{n}"[-5:] for n in range(max(1, generation - 100), generation)}
        found = [j for j in found if re.sub("-pre$", "", _text(_meta(j).get("name")))[-5:] not in earlier]
    if not found:
        return result
    # During an upgrade the "-pre" Job runs first. Report the newest unfinished Job.
    ordered = _newest(found)
    job = ([j for j in ordered if not _number(_as_dict(j.get("status")).get("succeeded"))] or ordered)[-1]
    name = _text(_meta(job).get("name"))
    status = _as_dict(job.get("status"))
    conditions = _conditions(job)
    result["job"] = name
    if _number(status.get("succeeded")) or "Complete" in conditions:
        return {**result, "state": "succeeded", "summary": f"Migration Job {name} succeeded."}

    owned = _newest([p for p in pods or [] if name in (_labels(p).get("job-name"), _labels(p).get("batch.kubernetes.io/job-name"))])
    attempts = _number(status.get("failed"))
    restarts = 0
    for pod in owned:
        pod_status = _as_dict(pod.get("status"))
        for entry in [*(pod_status.get("initContainerStatuses") or []), *(pod_status.get("containerStatuses") or [])]:
            entry = _as_dict(entry)
            state = _as_dict(entry.get("state"))
            ended = _as_dict(state.get("terminated"))
            last = _as_dict(_as_dict(entry.get("lastState")).get("terminated"))
            count = _number(entry.get("restartCount"))
            now_failed = _number(ended.get("exitCode")) != 0
            restarts += count
            if now_failed or (count and _number(last.get("exitCode")) != 0):
                failure = ended if now_failed else last
                result.update({"pod": _text(_meta(pod).get("name")), "container": _text(entry.get("name")),
                               "previous": not now_failed,
                               "detail": f"container {_text(entry.get('name'))} exited with code "
                                         f"{_number(failure.get('exitCode'))} ({_text(failure.get('reason')) or 'Error'})"})
    # With restartPolicy OnFailure, failed attempts appear as container restarts.
    attempts += restarts
    result["attempts"] = attempts
    failure = conditions.get("Failed") or conditions.get("FailureTarget")
    limit = _number(max_failures, 3)
    if failure:
        reason = ": ".join(t for t in (_text(failure.get("reason")), _text(failure.get("message"))) if t)
        result.update({"state": "failed", "final": True, "detail": "; ".join(t for t in (reason, result["detail"]) if t)})
        result["summary"] = f"Migration Job {name} failed."
    elif attempts and 0 < limit <= attempts:
        result.update({"state": "failed", "summary": f"Migration Job {name} failed {attempts} attempts and is still retrying."})
    elif attempts:
        result.update({"state": "retrying", "summary": f"Migration Job {name} is retrying after {attempts} failed attempt(s)."})
    else:
        since = _text(status.get("startTime"))
        result.update({"state": "active", "summary": f"Migration Job {name} is running{f' since {since}' if since else ''}."})
        if owned:
            result["pod"] = _text(_meta(owned[-1]).get("name"))
            result["container"] = "migrations"
    return result


def _api_body(value):
    if isinstance(value, dict):
        return value
    try:
        body = json.loads(value) if value else None
    except (TypeError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def gitlab_readiness(params):
    """Decide whether GitLab is ready. state is "ready", "waiting", or "failed"."""
    data = _as_dict(params)
    cr = _api_body(data.get("cr")) or {}
    lists, unreadable = {}, [] if cr else ["the GitLab resource"]
    for kind in ("jobs", "pods", "deployments", "statefulsets"):
        items = (_api_body(data.get(kind)) or {}).get("items")
        if not isinstance(items, list):
            unreadable.append(kind)
        lists[kind] = items if isinstance(items, list) else []

    meta, status = _meta(cr), _as_dict(cr.get("status"))
    release = _text(meta.get("name")) or "gitlab"
    phase = _text(status.get("phase"))
    values = _as_dict(_as_dict(_as_dict(cr.get("spec")).get("chart")).get("values"))

    def enabled(group, component):
        return _flag(_as_dict(_as_dict(values.get(group)).get(component)).get("enabled"), True)

    migration = gitlab_migration_status(cr, lists["jobs"], lists["pods"], data.get("max_failures", 3))
    pending, seen = [], set()
    for item in [*lists["deployments"], *lists["statefulsets"]]:
        app = _text(_labels(item).get("app"))
        if app not in GITLAB_CHECKED_WORKLOADS or _labels(item).get("release", release) != release:
            continue
        seen.add(app)
        if not gitlab_rollout_complete(item):
            state = _as_dict(item.get("status"))
            ready = _number(state.get("availableReplicas", state.get("readyReplicas")))
            wanted = _number(_as_dict(item.get("spec")).get("replicas"), 1)
            pending.append(f"{_text(_meta(item).get('name'))} ({ready}/{wanted} ready)")
    for app, (group, component) in GITLAB_REQUIRED_WORKLOADS.items():
        if app not in seen and enabled(group, component) and not unreadable:
            pending.append(f"{app} (not created yet)")

    available = _conditions(cr).get("Available")
    generation = _number(meta.get("generation"))
    current = _number(_as_dict(available).get("observedGeneration"), generation) >= generation
    running = phase.lower() in {"running", "ready"} and current
    migrated = migration["state"] == "succeeded" or (
        migration["state"] == "missing" and (not enabled("gitlab", "migrations") or running))

    if migration["state"] == "failed":
        state = "failed"
    elif running and migrated and not pending and not unreadable:
        state = "ready"
    else:
        state = "waiting"
    parts = [f"Phase: {phase or 'unknown'}.", migration["summary"]]
    if pending:
        parts.append(f"Workloads not ready: {', '.join(pending)}.")
    if unreadable:
        parts.append(f"ADO could not read {', '.join(unreadable)}.")
    notes = [_text(_as_dict(c).get("message")) for c in status.get("conditions") or []
             if _text(_as_dict(c).get("status")) == "False" and _text(_as_dict(c).get("type")) in {"Initialized", "Available"}]
    if state == "waiting" and any(notes):
        parts.append(f"Operator status: {'; '.join(n for n in notes if n)}.")
    return {"state": state, "phase": phase, "migration": migration, "pending": pending, "summary": " ".join(parts)}


MIGRATION_ADVICE = (
    (r"max_locks_per_transaction|out of shared memory",
     "PostgreSQL ran out of lock space. On ADO-managed PostgreSQL, rerun so ADO applies its tuning, or raise "
     "max_locks_per_transaction in gitlab_install_postgres_settings. On external PostgreSQL, ask the database "
     "administrator to raise max_locks_per_transaction and restart the server."),
    (r"too many clients|remaining connection slots",
     "PostgreSQL ran out of connections. Raise max_connections (GitLab requires at least 400)."),
    (r"password authentication failed|no pg_hba.conf entry|role \".*\" does not exist",
     "PostgreSQL rejected the GitLab credentials. Check Secret gitlab-db-secret and the database user and access rules."),
    (r"permission denied|must be owner|must be superuser|extension .* is not available",
     "The database user lacks a permission or extension. The user must own the database and be able to create "
     "the extensions GitLab requires, such as pg_trgm, btree_gist, and amcheck."),
    (r"statement timeout|lock timeout|deadlock detected",
     "A migration statement timed out or was blocked. Check for long-running queries and locks in PostgreSQL."),
    (r"could not connect|connection refused|could not translate host name|Connection timed out|server closed the connection",
     "The migration could not reach a dependency. Check that PostgreSQL, Redis, and Gitaly are running and reachable."),
    (r"No space left on device|could not extend file",
     "Storage is full. Free space or expand the affected volume."),
    (r"OOMKilled", "The migration container ran out of memory. Check node memory and namespace limits."),
    (r"DeadlineExceeded", "The migration ran longer than the Job deadline. Check database and storage performance."),
)


def _redact(line):
    line = re.sub(r"(://[^:/@\s]*:)[^@\s]+@", r"\1***@", line)
    line = re.sub(r"(?i)((?:password|passwd|secret|token|api[_-]?key)[\"']?\s*[=:]\s*[\"']?)[^\s\"',;]+", r"\1***", line)
    return re.sub(r"glpat-[A-Za-z0-9_.-]+", "***", line)


def gitlab_migration_errors(log):
    """Pick the error lines out of a migration log, without stack traces or secrets."""
    lines = []
    for raw in _text(log).splitlines():
        line = re.sub(r"\x1b\[[0-9;]*m", "", raw).strip()
        if not line or re.search(r"\.rb:\d+:in |^from \S+:\d+|See full trace", line):
            continue
        if line.startswith("{"):
            entry = _api_body(line) or {}
            if _text(entry.get("severity")).upper() in {"ERROR", "FATAL"}:
                message = _text(entry.get("exception.message") or entry.get("message") or entry.get("error"))
                if message:
                    lines.append(f"ERROR: {message}")
            continue
        lines.append(line)

    picked = []
    for index, line in enumerate(lines):
        if line.startswith(("WARNING", "NOTICE", "+ SUCCESS")):
            continue
        if re.search(r"\b(ERROR|FATAL|PANIC)\b|^Error\b|^error:|Exception|Error:|^Caused by|^Tasks: TOP|"
                     r"An error has occurred|aborted!|StandardError|failed to execute", line):
            picked.append(line)
            follow = lines[index + 1:index + 4]
            for extra in follow:
                if re.match(r"(HINT|DETAIL|CONTEXT):", extra) or (
                        line.endswith(("aborted!", "Caused by:", "failed to execute:", "this and later migrations canceled:"))
                        and extra == follow[0]):
                    picked.append(extra)
    if not picked:
        picked = [line for line in lines if not line.startswith(("WARNING", "NOTICE"))][-5:]
    unique = list(dict.fromkeys(_redact(line)[:400] for line in picked))
    return unique[:12]


def gitlab_migration_report(readiness, log, namespace=""):
    """Explain a failed or unfinished GitLab migration and how to retry it."""
    data = _as_dict(readiness)
    migration = _as_dict(data.get("migration"))
    state, job, pod = _text(migration.get("state")), _text(migration.get("job")), _text(migration.get("pod"))
    ns = _text(namespace) or "gitlab-system"
    if state in {"", "missing", "succeeded"}:
        return ""
    errors = gitlab_migration_errors(log) if state != "active" else []
    detail = _text(migration.get("detail"))
    parts = []
    if detail:
        parts.append(f"Details: {detail}.")
    if errors:
        parts.append("Migration log: " + " | ".join(errors))
    elif state != "active":
        parts.append("ADO could not read an error from the migration log.")
        if not pod:
            parts.append("Kubernetes removes the pod of a failed Job. For ADO-managed PostgreSQL, recent database "
                         f"errors are in 'oc exec deployment/gitlab-postgresql -n {ns} -c postgres -- "
                         "sh -c \"grep -h -A1 ERROR /var/lib/pgsql/data/userdata/log/* | tail -20\"'.")
    text = " ".join([detail, *errors])
    advice = next((hint for pattern, hint in MIGRATION_ADVICE if re.search(pattern, text, re.I)), "")
    if advice:
        parts.append(advice)
    inspect = f"'oc describe job {job} -n {ns}'"
    if pod:
        logs = f"oc logs {pod} -c {_text(migration.get('container')) or 'migrations'} -n {ns}"
        if _flag(migration.get("previous")):
            logs += " --previous"
        inspect = f"'{logs}' and {inspect}"
    parts.append(f"Inspect with {inspect}.")
    if state == "active":
        parts.append("The migration is still active and ADO left it running. Rerun to keep waiting, or raise "
                     "gitlab_install_ready_retries.")
    else:
        parts.append(f"ADO left Job {job} and the database in place. After correcting the cause, delete only that "
                     f"Job with 'oc delete job {job} -n {ns}' so the GitLab Operator starts a new one, then rerun. "
                     "Keep the namespace, the database, and its volume.")
    return " ".join(parts)


def wait(get, namespace, retries, delay, max_failures):
    """Poll until GitLab is ready, a migration failed, or the retries run out.

    get(path) returns the response body of a GET request, or None.
    """
    paths = {
        "cr": f"/apis/apps.gitlab.com/v1beta1/namespaces/{namespace}/gitlabs/gitlab",
        "jobs": f"/apis/batch/v1/namespaces/{namespace}/jobs",
        "pods": f"/api/v1/namespaces/{namespace}/pods",
        "deployments": f"/apis/apps/v1/namespaces/{namespace}/deployments",
        "statefulsets": f"/apis/apps/v1/namespaces/{namespace}/statefulsets",
    }
    # Kubernetes deletes the pod when a Job fails, so keep the log of the latest failed attempt.
    seen, log = None, ""
    for attempt in range(max(0, retries) + 1):
        if attempt:
            time.sleep(delay)
        result = gitlab_readiness({**{key: get(path) for key, path in paths.items()}, "max_failures": max_failures})
        migration = result["migration"]
        key = (migration["job"], migration["attempts"])
        if seen and seen[0] != key[0]:
            seen, log = None, ""
        if migration["state"] in {"failed", "retrying"} and migration["pod"] and key != seen:
            query = urlencode({"container": migration["container"], "tailLines": 1000,
                               "previous": "true" if migration["previous"] else "false"})
            latest = get(f"/api/v1/namespaces/{namespace}/pods/{migration['pod']}/log?{query}")
            if latest:
                seen, log = key, latest
        if result["state"] != "waiting":
            break
    result["report"] = gitlab_migration_report(result, log, namespace)
    return result
