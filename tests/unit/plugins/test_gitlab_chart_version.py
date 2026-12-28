"""GitLab chart version parsing and selection."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins/filter/gitlab_chart_version.py"

WEBHOOK = (
    'chart version 10.3.2 not supported; please use one of the following: '
    '10.7.0, 10.6.5, 10.5.13'
)


def _load():
    spec = importlib.util.spec_from_file_location("gitlab_chart_version", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_webhook_message_lists_supported_versions():
    mod = _load()
    assert mod.gitlab_chart_supported_versions(WEBHOOK) == [
        "10.5.13",
        "10.6.5",
        "10.7.0",
    ]
    assert mod.gitlab_chart_newest(mod.gitlab_chart_supported_versions(WEBHOOK)) == "10.7.0"


def test_unrelated_admission_error_does_not_invent_versions():
    mod = _load()
    assert mod.gitlab_chart_supported_versions("spec.chart.version: Invalid value") == []


def test_fresh_auto_selects_newest_supported_version():
    mod = _load()
    result = mod.gitlab_chart_resolve("auto", "", ["10.5.13", "10.7.0", "10.6.5"])
    assert result["ok"] is True
    assert result["version"] == "10.7.0"
    assert result["mode"] == "auto"


def test_fresh_explicit_supported_version_is_kept():
    mod = _load()
    result = mod.gitlab_chart_resolve("10.6.5", "", ["10.5.13", "10.6.5", "10.7.0"])
    assert result["ok"] is True
    assert result["version"] == "10.6.5"


def test_fresh_explicit_unsupported_version_fails():
    mod = _load()
    result = mod.gitlab_chart_resolve("10.3.2", "", ["10.5.13", "10.6.5", "10.7.0"])
    assert result["ok"] is False
    assert "10.3.2" in result["reason"]
    assert "10.7.0" in result["reason"]


def test_discovery_failure_does_not_guess():
    mod = _load()
    result = mod.gitlab_chart_resolve("auto", "", [])
    assert result["ok"] is False
    assert "does not guess" in result["reason"]


def test_existing_install_keeps_installed_version():
    mod = _load()
    result = mod.gitlab_chart_resolve("auto", "10.6.5", ["10.7.0", "10.6.5"])
    assert result["ok"] is True
    assert result["version"] == "10.6.5"
    assert result["mode"] == "preserve"


def test_existing_install_rejects_a_different_explicit_version():
    mod = _load()
    result = mod.gitlab_chart_resolve("10.7.0", "10.6.5", ["10.7.0", "10.6.5"])
    assert result["ok"] is False
    assert "10.6.5" in result["reason"]
