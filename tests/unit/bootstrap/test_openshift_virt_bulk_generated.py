# SPDX-License-Identifier: GPL-3.0-or-later
"""Bulk VM playbook and job template seeds stay wired to the existing role."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PLAYBOOK = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/provision"
    / "ado-provision-openshift-virt-vms-bootstrap.yml"
)
SINGLE = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/provision"
    / "ado-provision-openshift-virt-vm-bootstrap.yml"
)
JT = ROOT / "roles/bootstrap_controller/files/job_templates/ado-provision-openshift-virt-vms-bootstrap.jt.yml"
DEFAULTS = ROOT / "roles/bootstrap_generate_playbook_repo/defaults/main.yml"
CONTROLLER = ROOT / "roles/bootstrap_controller/tasks/generate_aap_configs.yml"


def test_bulk_playbook_loops_the_existing_virtualization_role():
    text = PLAYBOOK.read_text()
    assert "infra.automation_development_office.ocp_virtualization" in text
    assert "ocp_virt_bulk_plan" in text
    assert "openshift_virt_bulk" in text
    assert SINGLE.is_file()
    single = SINGLE.read_text()
    assert "infra.automation_development_office.ocp_virtualization" in single
    assert "ado_vm_self_service" in single


def test_bulk_job_template_points_at_the_bulk_playbook():
    text = JT.read_text()
    assert "ADO | Provision OpenShift Virt VMs" in text
    assert "playbooks/provision/ado-provision-openshift-virt-vms-bootstrap.yml" in text


def test_generation_copies_the_bulk_playbook_and_maps_the_job_template():
    defaults = DEFAULTS.read_text()
    assert "ado-provision-openshift-virt-vms-bootstrap.yml" in defaults
    controller = CONTROLLER.read_text()
    assert "ado-provision-openshift-virt-vms-bootstrap.jt.yml" in controller
