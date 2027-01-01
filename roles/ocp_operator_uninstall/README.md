# Role: infra.automation_development_office.ocp_operator_uninstall

Remove an installed OLM operator after its custom resources are gone. Component
roles such as `ocp_acm` and `ocp_virtualization_install` call this role. It
discovers the installed Subscription and CSV, waits for normal deletion, and
never removes finalizers.

## Role Author

Automation Development Office

## ✅ Role Requirements

- OpenShift API access (`kubernetes.core`)
- The calling role has already removed the operator's custom resources, or is
  about to wait for that cleanup

## 📦 Role Variables

| Variable | Description |
|----------|-------------|
| `ocp_operator_uninstall_owned_crds` | CRDs the operator owns. A CSV that owns one of these is treated as this operator. Required. |
| `ocp_operator_uninstall_packages` | Known OLM package names. Used when the CSV identity label is missing. |
| `ocp_operator_uninstall_csv_names` | Known CSV name prefixes. |
| `ocp_operator_uninstall_namespace` | Namespace to check when no operator is installed. Required. |
| `ocp_operator_uninstall_retries` / `ocp_operator_uninstall_delay` | Wait for each resource to finish normal cleanup (default 60 x 10 seconds). |
| `ocp_operator_uninstall_related_crds` | CRDs listed in stuck-resource diagnostics. |
| `ocp_operator_uninstall_watch_namespace` | Namespace inspected for deployments and warning events when a delete sticks. |
| `ocp_operator_uninstall_hint` | Extra diagnostic sentence shown when a resource is still present. |
| `ocp_operator_uninstall_remove_namespace` | Delete the operator namespace only when it is empty of other operators, workloads, storage, and credential Secrets (default `true`). |
| `ocp_operator_uninstall_remove_crds` | Delete CRDs owned by the operator when they hold no resources (default `false`). |
| `ocp_operator_uninstall_keep_secret_selectors` | Label selectors of credential Secrets that keep the namespace in place. |
| `ocp_operator_uninstall_console_plugins` | Console plug-in names to drop after their ConsolePlugin is gone. |
| `ocp_operator_uninstall_webhook_names` | Webhook and APIService names to consider for stale cleanup. |
| `ocp_operator_uninstall_webhook_labels` | Label selector that identifies this operator's webhooks. |
| `ocp_operator_uninstall_webhook_namespaces` | Namespaces whose Services decide whether a webhook is stale. |

The role sets `ocp_operator_uninstall_handled_namespaces` so later
`ocp_operator_subscription`, `ocp_operatorgroups`, and `ocp_namespace` tasks
from earlier playbooks skip a second absent pass.

## 🚀 Role Usage

```yaml
- hosts: localhost
  roles:
    - role: infra.automation_development_office.ocp_operator_uninstall
      vars:
        ocp_operator_uninstall_owned_crds:
          - hyperconvergeds.hco.kubevirt.io
        ocp_operator_uninstall_namespace: openshift-cnv
        ocp_operator_uninstall_packages:
          - kubevirt-hyperconverged
```

Discovery matches the CSV that owns the listed CRDs. Package names are a
fallback, not the only identity. Copied CSVs (`olm.copiedFrom`) are ignored.
If the same operator is installed in more than one namespace, the role fails
and removes nothing.

The Subscription is deleted before the CSV so OLM cannot reinstall it. Each
delete waits until the object is gone. If it is still present after the wait,
the role fails with remaining finalizers, conditions, related resources,
unready deployments, warning events, and `oc get` commands. Finalizers stay
in place.

A stale webhook is removed only when its backing Service is already gone. The
namespace is kept when another operator, workload, PVC, snapshot, object
claim, or matching credential Secret is still there. Namespace deletion is
not used as a substitute for operator removal.

## 🧪 Role Molecule Testing

No Molecule scenario ships with this role. It is covered by the ACM and
OpenShift Virtualization uninstall tests in
`tests/unit/roles/test_acm_virt_uninstall_playbook.py`.

## 📁 Role Structure

```text
roles/ocp_operator_uninstall/
  README.md
  defaults/main.yml
  meta/main.yml
  tasks/main.yml
  tasks/discover.yml
  tasks/read.yml
  tasks/read_apis.yml
  tasks/delete.yml
  tasks/delete_one.yml
  tasks/stuck.yml
  tasks/webhooks.yml
  tasks/console.yml
  tasks/crds.yml
```
