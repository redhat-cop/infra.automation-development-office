# Role: infra.automation_development_office.ocp_virtualization_install

Install and wait for the OpenShift Virtualization (CNV / HyperConverged)
operator on an OpenShift cluster. On `state=absent`, remove HyperConverged and
then the installed operator.

## Role Author

Automation Development Office

## ✅ Role Requirements

- OpenShift API access (`kubernetes.core`)
- OperatorHub catalog access for the OpenShift Virtualization package
  (commonly `kubevirt-hyperconverged`)

## 📦 Role Variables

| Variable | Description |
|----------|-------------|
| `state` | `present` (default) creates HyperConverged; `absent` uninstalls OpenShift Virtualization |
| `name_space` / `operator_namespace` | Target namespace (typically `openshift-cnv`) |
| `operator_name` | Subscription package name used on install |
| `operator_name_substring` | CSV / deployment match string used on install |
| `ocp_virtualization_install_enable_kube_secondary_dns` | When `true`, set HyperConverged `featureGates.deployKubeSecondaryDNS` (default `false`) |
| `ocp_virtualization_install_hco_delete_retries` / `ocp_virtualization_install_hco_delete_delay` | Wait for each resource to finish normal cleanup (default 90 x 10 seconds) |
| `ocp_virtualization_install_remove_operator` | After HyperConverged is gone, remove the operator (default `true`) |
| `ocp_virtualization_install_remove_namespace` | Remove the operator namespace when nothing else uses it (default `true`) |
| `ocp_virtualization_install_remove_crds` | Remove empty CRDs owned by the operator (default `true`) |
| `ocp_virtualization_install_operator_packages` | Known OLM package names. Uninstall finds the installed CSV by the HyperConverged CRD it owns. |
| `ocp_virtualization_install_csv_names` | Known CSV name prefixes |
| `ocp_virtualization_install_console_plugins` | Console plug-in names to drop after uninstall (default `kubevirt-plugin`) |

`state=present` waits until the matching CSV phase is `Succeeded`, creates
HyperConverged, then waits until that CR reports `Available=True`. A Succeeded
CSV alone is not treated as ready.

## 🚀 Role Usage

```yaml
- hosts: localhost
  roles:
    - role: infra.automation_development_office.ocp_virtualization_install
```

Uninstall:

```yaml
- hosts: localhost
  roles:
    - role: infra.automation_development_office.ocp_virtualization_install
      vars:
        state: absent
```

`state=absent` finds the installed Subscription and CSV from the
HyperConverged CRD, so a renamed package or a different supported version is
still removed. It stops, and removes nothing, when virtual machines, VM
disks, snapshots, user DataVolumes, or other persistent data exist. Default
SSP boot images and their temporary import disks are not treated as user
data.

When the cluster is clear, the role deletes HyperConverged, waits for KubeVirt,
CDI, SSP, and the other HyperConverged components, then removes the
Subscription, CSV, empty namespace, and empty CRDs. Finalizers are never
removed. Namespace deletion is used only after the operator and its resources
are gone and the namespace is empty. A second `state=absent` is a no-op.
Using AAP and Without AAP run the same playbook.

If HyperConverged is still present, read the remaining finalizers in the job
log, confirm no VMs remain with
`oc get virtualmachines,virtualmachineinstances -A`, then rerun with
`state=absent`.

## 🧪 Role Molecule Testing

No Molecule scenario ships with this role yet. Validate install with the
OpenShift **Deploy OpenShift Virtualization** JT after bootstrap. Uninstall
discovery, VM protection, and stuck diagnostics are covered by
`tests/unit/roles/test_acm_virt_uninstall_playbook.py`.

## 📁 Role Structure

```text
roles/ocp_virtualization_install/
  README.md
  defaults/main.yml
  meta/main.yml
  tasks/main.yml
  tasks/absent.yml
```
