# SPDX-License-Identifier: GPL-3.0-or-later
"""Console plugins and Console Banner generate independent playbooks and job templates."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PLUGIN_PLAYBOOK = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/openshift"
    / "ado-configure-console-plugins-bootstrap.yml"
)
BANNER_PLAYBOOK = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/openshift"
    / "ado-configure-console-banner-bootstrap.yml"
)
PLUGIN_JT = (
    ROOT
    / "roles/bootstrap_controller/files/job_templates"
    / "ado-console-plugins-configure-bootstrap.jt.yml"
)
BANNER_JT = (
    ROOT
    / "roles/bootstrap_controller/files/job_templates"
    / "ado-console-configure-bootstrap.jt.yml"
)
DEFAULTS = ROOT / "roles/bootstrap_generate_playbook_repo/defaults/main.yml"
CONTROLLER = ROOT / "roles/bootstrap_controller/tasks/generate_aap_configs.yml"
ENV_TASKS = ROOT / "roles/bootstrap_generate_env_vars/tasks/main.yml"
WORKFLOW = (
    ROOT
    / "roles/bootstrap_controller/files/workflows"
    / "ado-openshift-workflow-bootstrap.wf.yml"
)
OVERLAY = (
    ROOT
    / "roles/bootstrap_generate_env_vars/files"
    / "overlay_preflight_component_values.py"
)


def test_plugins_playbook_uses_the_plugins_role_only():
    text = PLUGIN_PLAYBOOK.read_text()
    assert "infra.automation_development_office.ocp_console_plugins" in text
    assert "ocp_console_banner" not in text
    assert "component: console" in text
    assert "vars_console.yml" in text


def test_banner_playbook_still_uses_the_banner_role_only():
    text = BANNER_PLAYBOOK.read_text()
    assert "infra.automation_development_office.ocp_console_banner" in text
    assert "ocp_console_plugins" not in text
    assert "component: console_banner" in text
    assert "vars_console_banner.yml" in text


def test_job_templates_keep_distinct_names_and_playbooks():
    plugins = PLUGIN_JT.read_text()
    banner = BANNER_JT.read_text()
    assert "ADO | Configure Console Plugins" in plugins
    assert "playbooks/openshift/ado-configure-console-plugins-bootstrap.yml" in plugins
    assert "ADO | Configure Console Banner" in banner
    assert "playbooks/openshift/ado-configure-console-banner-bootstrap.yml" in banner
    assert "ADO | Configure Console Plugins" not in banner


def test_generation_maps_plugins_and_banner_to_separate_keys():
    defaults = DEFAULTS.read_text()
    controller = CONTROLLER.read_text()
    env_tasks = ENV_TASKS.read_text()
    workflow = WORKFLOW.read_text()
    overlay = OVERLAY.read_text()

    assert "app: console" in defaults
    assert "ado-configure-console-plugins-bootstrap.yml" in defaults
    assert "app: console_banner" in defaults
    assert "ado-console-plugins-configure-bootstrap.jt.yml" in controller
    assert "ado-console-configure-bootstrap.jt.yml" in controller
    assert "['console_banner']" in env_tasks
    assert "Configure Console Plugins" in workflow
    assert "ADO | Configure Console Plugins" in workflow
    assert "Configure Console Banner" in workflow
    assert 'if component == "console":' in overlay
    assert "ocp_console_plugins_enable" in overlay
