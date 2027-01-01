# SPDX-License-Identifier: GPL-3.0-or-later
"""Console plug-in role preserves unrelated enabled plug-ins and does not install operators."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TASKS = (ROOT / "roles/ocp_console_plugins/tasks/main.yml").read_text()
DEFAULTS = (ROOT / "roles/ocp_console_plugins/defaults/main.yml").read_text()
README = (ROOT / "roles/ocp_console_plugins/README.md").read_text()


def test_role_reads_registered_plugins_and_cluster_console():
    assert "kind: ConsolePlugin" in TASKS
    assert "kind: Console" in TASKS
    assert "name: cluster" in TASKS
    assert "ocp_console_plugins_enable" in DEFAULTS
    assert "ocp_console_plugins_disable" in DEFAULTS


def test_role_preserves_unlisted_plugins_and_skips_unchanged_patch():
    assert "ocp_console_plugins_current" in TASKS
    assert "difference(ocp_console_plugins_disable_normalized)" in TASKS
    assert "(ocp_console_plugins_desired | sort)" in TASKS
    assert "(ocp_console_plugins_current | sort)" in TASKS


def test_role_does_not_install_operators_or_touch_banners():
    lowered = TASKS.lower()
    assert "subscription" not in lowered
    assert "consoleNotification".lower() not in lowered
    assert "ocp_console_banner" not in TASKS
    assert "does not install operators" in README
