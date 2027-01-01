# SPDX-License-Identifier: GPL-3.0-or-later
"""Bulk VM list planning for OpenShift Virtualization."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _load():
    path = ROOT / "plugins" / "filter" / "ocp_virt_bulk.py"
    spec = importlib.util.spec_from_file_location("ocp_virt_bulk_filter", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


F = _load()

SHARED = {
    "namespace": "team-a",
    "source_name": "rhel9",
    "storage_class": "nfs-storage",
    "ssh_public_key": "ssh-ed25519 AAAA test",
    "prefix_length": 24,
    "gateway": "192.0.2.1",
    "dns_servers": "192.0.2.53",
    "cloud_user": "cloud-user",
}


def test_empty_list_is_refused():
    plan = F.ocp_virt_bulk_plan({"vms": []}, SHARED)
    assert plan["vms"] == []
    assert plan["problems"]


def test_plan_inherits_shared_defaults_and_builds_cloud_init():
    plan = F.ocp_virt_bulk_plan(
        {
            "dns_domain": "example.test",
            "vms": [
                {"vm_name": "rhel-vm-01", "static_ip": "192.0.2.10"},
                {"vm_name": "rhel-vm-02", "static_ip": "192.0.2.11"},
            ],
        },
        SHARED,
    )
    assert plan["problems"] == []
    assert [vm["vm_name"] for vm in plan["vms"]] == ["rhel-vm-01", "rhel-vm-02"]
    assert plan["vms"][0]["namespace"] == "team-a"
    assert plan["vms"][0]["hostname"] == "rhel-vm-01.example.test"
    assert plan["vms"][0]["storage_class"] == "nfs-storage"
    assert "hostname: rhel-vm-01.example.test" in plan["vms"][0]["cloud_init_user_data"]
    assert "192.0.2.10/24" in plan["vms"][0]["cloud_init_network_data"]
    assert "ssh-ed25519 AAAA test" in plan["vms"][0]["cloud_init_user_data"]


def test_duplicate_names_and_overlapping_ips_are_reported():
    plan = F.ocp_virt_bulk_plan(
        {
            "vms": [
                {
                    "vm_name": "web-01",
                    "namespace": "team-a",
                    "static_ip": "192.0.2.10",
                    "storage_class": "sc",
                },
                {
                    "vm_name": "web-01",
                    "namespace": "team-a",
                    "static_ip": "192.0.2.10",
                    "storage_class": "sc",
                },
            ]
        },
        SHARED,
    )
    joined = " ".join(plan["problems"])
    assert "Duplicate VM name" in joined
    assert "Overlapping IP" in joined


def test_invalid_name_is_reported():
    plan = F.ocp_virt_bulk_plan(
        {"vms": [{"vm_name": "Bad_Name", "namespace": "team-a", "storage_class": "sc"}]},
        SHARED,
    )
    assert any("not a valid Kubernetes name" in item for item in plan["problems"])
