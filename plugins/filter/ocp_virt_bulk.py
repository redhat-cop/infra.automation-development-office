# Copyright: Contributors to the Automation Development Office project
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Plan a reviewed list of OpenShift Virtualization VMs for the bulk playbook.

The playbook loops ``ocp_virtualization`` once per VM. This filter only builds
and checks that list. It never contacts the cluster.
"""

from __future__ import annotations

import ipaddress
import re

DOCUMENTATION = r"""
  name: ocp_virt_bulk
  short_description: Build and check a bulk OpenShift Virtualization VM list
  version_added: "2.1.4"
  description:
    - ocp_virt_bulk_plan turns the reviewed bulk settings into per-VM values
      and cloud-init, or returns the problems that must be fixed first.
  options: {}
"""

_DNS_LABEL = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")


def _text(value):
    return "" if value is None else str(value).strip()


def _as_int(value, fallback):
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _dns_servers(value):
    if isinstance(value, (list, tuple)):
        return [_text(item) for item in value if _text(item)]
    return [part.strip() for part in _text(value).split(",") if part.strip()]


def _hostname(vm_name, dns_domain, explicit):
    if _text(explicit):
        return _text(explicit)
    domain = _text(dns_domain).lstrip(".")
    return f"{vm_name}.{domain}" if domain else vm_name


def _cloud_init_user_data(hostname, cloud_user, ssh_key):
    lines = [
        "#cloud-config",
        f"hostname: {hostname}",
        "ssh_pwauth: false",
        "disable_root: true",
        "users:",
        "  - default",
        f"  - name: {cloud_user}",
        "    sudo: ALL=(ALL) NOPASSWD:ALL",
        "    shell: /bin/bash",
        "    lock_passwd: true",
    ]
    if ssh_key:
        lines.extend(["    ssh_authorized_keys:", f"      - {ssh_key}"])
    return "\n".join(lines) + "\n"


def _cloud_init_network_data(static_ip, prefix_length, gateway, dns_servers, interface_name):
    if not static_ip:
        return ""
    iface = interface_name or "eth0"
    lines = [
        "version: 2",
        "ethernets:",
        f"  {iface}:",
        "    dhcp4: false",
        "    addresses:",
        f"      - {static_ip}/{prefix_length}",
    ]
    if gateway:
        lines.append(f"    gateway4: {gateway}")
    servers = _dns_servers(dns_servers)
    if servers:
        lines.append("    nameservers:")
        lines.append("      addresses:")
        lines.extend([f"        - {server}" for server in servers])
    return "\n".join(lines) + "\n"


def _valid_ipv4(value):
    try:
        ipaddress.IPv4Address(_text(value))
    except ValueError:
        return False
    return True


def ocp_virt_bulk_plan(bulk, shared=None):
    """Return ``{vms, problems}`` for the bulk provision playbook.

    ``bulk`` is ``openshift_virt_bulk`` from group_vars. ``shared`` is the
    Single VM defaults the bulk list inherits when a row leaves a field blank.
    """
    bulk = bulk if isinstance(bulk, dict) else {}
    shared = shared if isinstance(shared, dict) else {}
    problems = []
    raw_vms = bulk.get("vms") if isinstance(bulk.get("vms"), list) else []
    if not raw_vms:
        return {
            "vms": [],
            "problems": [
                "openshift_virt_bulk.vms is empty. Generate and review the VM list first."
            ],
        }
    if len(raw_vms) > 50:
        problems.append("Bulk provisioning is limited to 50 VMs in one list.")

    prefix_length = _as_int(shared.get("prefix_length"), 24)
    gateway = _text(shared.get("gateway"))
    dns_servers = shared.get("dns_servers", "")
    interface_name = _text(shared.get("interface_name")) or "eth0"
    ssh_key = _text(shared.get("ssh_public_key"))
    dns_domain = _text(bulk.get("dns_domain"))

    vms = []
    seen_names = set()
    seen_ips = set()
    for index, raw in enumerate(raw_vms, start=1):
        raw = raw if isinstance(raw, dict) else {}
        vm_name = _text(raw.get("vm_name"))
        namespace = (
            _text(raw.get("namespace"))
            or _text(bulk.get("namespace"))
            or _text(shared.get("namespace"))
        )
        hostname = _hostname(vm_name, dns_domain, raw.get("hostname"))
        static_ip = _text(raw.get("static_ip"))
        storage_class = _text(raw.get("storage_class")) or _text(shared.get("storage_class"))
        source_name = _text(raw.get("source_name")) or _text(shared.get("source_name")) or "rhel9"
        row = f"VM {index}"

        if not vm_name:
            problems.append(f"{row}: vm_name is required.")
        elif not _DNS_LABEL.match(vm_name) or len(vm_name) > 63:
            problems.append(f"{row}: '{vm_name}' is not a valid Kubernetes name.")
        elif vm_name in seen_names:
            problems.append(f"Duplicate VM name '{vm_name}'.")
        seen_names.add(vm_name)

        if not namespace:
            problems.append(f"{row}: namespace is required.")
        if not storage_class:
            problems.append(f"{row}: storage_class is required.")
        if not source_name:
            problems.append(f"{row}: source_name is required.")
        if static_ip:
            if not _valid_ipv4(static_ip):
                problems.append(f"{row}: '{static_ip}' is not a valid IPv4 address.")
            elif static_ip in seen_ips:
                problems.append(f"Overlapping IP {static_ip}.")
            seen_ips.add(static_ip)

        cloud_user = _text(raw.get("cloud_user")) or _text(shared.get("cloud_user")) or "cloud-user"
        vms.append(
            {
                "vm_name": vm_name,
                "hostname": hostname,
                "namespace": namespace,
                "static_ip": static_ip,
                "source_kind": "DataSource",
                "source_name": source_name,
                "source_namespace": _text(raw.get("source_namespace"))
                or _text(shared.get("source_namespace"))
                or "openshift-virtualization-os-images",
                "preference": _text(raw.get("preference"))
                or _text(shared.get("preference"))
                or "rhel.9",
                "instance_type": _text(raw.get("instance_type"))
                or _text(shared.get("instance_type"))
                or "custom",
                "cpu_cores": _as_int(raw.get("cpu_cores"), _as_int(shared.get("cpu_cores"), 2)),
                "memory": _text(raw.get("memory")) or _text(shared.get("memory")) or "4Gi",
                "storage_class": storage_class,
                "root_disk_size": _text(raw.get("root_disk_size"))
                or _text(shared.get("root_disk_size"))
                or "40Gi",
                "network_mode": _text(raw.get("network_mode"))
                or _text(shared.get("network_mode"))
                or "bridge",
                "network_name": _text(raw.get("network_name"))
                or _text(shared.get("network_name"))
                or "lan",
                "multus_network_name": _text(raw.get("multus_network_name"))
                or _text(shared.get("multus_network_name")),
                "cloud_user": cloud_user,
                "start": (
                    raw.get("start") if raw.get("start") is not None else shared.get("start", True)
                ),
                "cloud_init_user_data": _cloud_init_user_data(hostname, cloud_user, ssh_key),
                "cloud_init_network_data": _cloud_init_network_data(
                    static_ip, prefix_length, gateway, dns_servers, interface_name
                ),
            }
        )

    return {"vms": vms, "problems": problems}


class FilterModule:
    """Ansible filters for bulk OpenShift Virtualization provisioning."""

    def filters(self):
        return {"ocp_virt_bulk_plan": ocp_virt_bulk_plan}
