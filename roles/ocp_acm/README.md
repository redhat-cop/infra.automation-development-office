# Role: infra.automation_development_office.ocp_acm

Deploy the ACM MultiClusterHub CR, wait until it is **Running**, keep the ACM
console component enabled, and enable OpenShift Console plug-ins (`acm`,
`mce`) so **Fleet Management** (or **All Clusters**) appears in the web
console.

On **`state=absent`**, remove ACM in the supported dependency order and wait
for operator-managed cleanup. Finalizers are never removed. If a resource is
still present after the wait, the role fails with remaining finalizers and
the commands to inspect it. External S3 buckets, observability credentials,
and unrelated resources stay in place. User workload monitoring is left as
it was found.

On **`state=present`**, if MultiClusterHub or MultiClusterEngine is already
**Uninstalling**, finish that uninstall first (default
`ocp_acm_heal_stuck_uninstall=true`), then install. Heal finishes hub cleanup
and does not remove the ACM operator. Also creates a missing `local-cluster`
Namespace when the ManagedCluster exists without one.

## Role Author

Automation Development Office

## ✅ Role Requirements

- OpenShift API access (`kubernetes.core`)
- ACM operator Subscription / CSV already installed (typically via
  `infra.automation_development_office.ocp_operator_subscription` + `infra.automation_development_office.ocp_wait_operator`)

## 📦 Role Variables

| Variable | Description |
|----------|-------------|
| `name_space` / `operator_namespace` | ACM hub namespace (default `open-cluster-management`) |
| `ocp_acm_mch_name` | MultiClusterHub name (default `multiclusterhub`) |
| `ocp_acm_mce_name` | MultiClusterEngine name (default `multiclusterengine`) |
| `ocp_acm_clustermanager_name` | ClusterManager name (default `cluster-manager`) |
| `ocp_acm_local_cluster_name` | Local ManagedCluster name (default `local-cluster`) |
| `ocp_acm_availability_config` | MCH `availabilityConfig` (default `High`) |
| `ocp_acm_mch_retries` / `ocp_acm_mch_delay` | Wait loop for MCH `status.phase=Running` |
| `ocp_acm_uninstall_retries` / `ocp_acm_uninstall_delay` | Wait for each resource to finish normal cleanup (default 120 x 10 seconds) |
| `ocp_acm_heal_stuck_uninstall` | On present, finish Uninstalling MCH/MCE first (default `true`) |
| `ocp_acm_prep_for_ado_resources` | On present, detect leftovers, print a message, and clean stale webhooks / stuck uninstall before ADO hub resources (default `true`) |
| `ocp_acm_observability_reset_mco` | When observability is enabled, delete existing MultiClusterObservability before recreate (default `false`) |
| `ocp_acm_policy_enabled` | Message flag when ADO ACM policies are in scope (default `false`) |
| `ocp_acm_absent_cleanup_mce` | On absent, also remove a leftover MultiClusterEngine that this hub created (default `true`) |
| `ocp_acm_absent_cleanup_clustermanager` | On absent, remove ClusterManager (default `true`) |
| `ocp_acm_absent_cleanup_local_cluster` | On absent, remove `local-cluster` ManagedCluster (default `true`) |
| `ocp_acm_absent_remove_operator` | On absent, remove the ACM operator after the hub is gone (default `true`) |
| `ocp_acm_absent_remove_namespace` | On absent, remove the hub namespace only when it holds no other operators, workloads, storage, or credentials (default `true`) |
| `ocp_acm_absent_remove_agent_service` | On absent, allow deletion of AgentServiceConfig (default `false`; presence otherwise stops the uninstall) |
| `ocp_acm_absent_stop_policy_addon` | Turn off the local policy add-on before deleting MultiClusterHub (default `true`) |
| `ocp_acm_absent_policy_addon_retries` | Wait for the policy add-on to start deleting (default `12`) |
| `ocp_acm_operator_packages` | Known ACM OLM package names. The installed CSV is found by the MultiClusterHub CRD it owns. |
| `ocp_acm_absent_keep_secret_selectors` | Label selectors of credential Secrets that keep the hub namespace in place |
| `ocp_acm_cleanup_stale_webhooks` | Remove known ACM validating webhooks whose Service is gone (default `true`) |
| `ocp_acm_stale_validating_webhooks` | Allowlisted webhook names to consider for stale cleanup |
| `ocp_acm_uninstall_webhooks` | Additional webhooks from the upstream ACM cleanup procedure |
| `ocp_acm_enable_console_component` | Keep MCH `console` component enabled (default `true`) |
| `ocp_acm_enable_console_plugins` | Patch Console operator `spec.plugins` (default `true`) |
| `ocp_acm_console_plugins` | Plug-in names to enable (default `acm`, `mce`) |
| `ocp_acm_observability_enabled` | When ``true``, deploy Multicluster Observability (default ``false``). |
| `ocp_acm_observability_s3_bucket` / `_endpoint` / `_access_key` / `_secret_key` | Required S3-compatible object storage for Thanos when observability is enabled. |
| `ocp_acm_observability_s3_insecure` | Thanos ``insecure`` flag (default ``true`` for lab HTTP object storage). |
| `ocp_acm_observability_storage_class` | Optional StorageClass for MCO PVCs. |
| `state` | `present` (default) or `absent` |

## 🚀 Role Usage

```yaml
- hosts: localhost
  roles:
    - role: infra.automation_development_office.ocp_acm
```

Uninstall:

```yaml
- hosts: localhost
  roles:
    - role: infra.automation_development_office.ocp_acm
      vars:
        state: absent
```

`state=absent` follows this order:

1. Stop if other clusters are still managed, or if AgentServiceConfig exists
   and `ocp_acm_absent_remove_agent_service` is false.
2. Remove DiscoveryConfig, AgentServiceConfig when allowed, and
   MultiClusterObservability. Object storage and the observability namespace
   stay.
3. Turn off the local policy add-on so it can clean up while its controllers
   still run.
4. Delete MultiClusterHub and wait for the operator to finish.
5. Remove a leftover MultiClusterEngine, `local-cluster`, and ClusterManager
   that this hub created. An engine installed separately is kept.
6. Remove the ACM operator, then the hub namespace only when it is empty.
   ACM custom resource definitions stay installed.

A second `state=absent` is a no-op. Using AAP and Without AAP run the same
playbook.

If MultiClusterHub, MultiClusterEngine, or another hub resource is still
present, read the remaining finalizers in the job log, confirm the controller
for each finalizer is running, then rerun with `state=absent`. Do not clear
finalizers to force the uninstall through.

After a successful present run, refresh the OpenShift console and open
**Fleet Management** (older OCP: cluster switcher → **All Clusters**).
First-time ACM install commonly takes 15–30 minutes before MCH reports
Running. Re-running `state=present` (including via the OpenShift workflow)
converges only — it does not delete/recreate MultiClusterHub. The console
component patch is skipped when `console` is already enabled so reruns stay
idempotent.

## 🧪 Role Molecule Testing

```bash
cd extensions/molecule
molecule test -s ocp_acm
```

Uninstall order, stuck diagnostics, and preserved storage are covered by
`tests/unit/roles/test_acm_virt_uninstall_playbook.py`.

## 📁 Role Structure

```text
roles/ocp_acm/
  README.md
  defaults/main.yml
  meta/main.yml
  tasks/main.yml
  tasks/present.yml
  tasks/absent.yml
  tasks/prep_for_ado_resources.yml
  tasks/finish_stuck_uninstall.yml
  tasks/cleanup_hub.yml
  tasks/uninstall_steps.yml
  tasks/stop_policy_addon.yml
  tasks/uninstall_report.yml
  tasks/cleanup_stale_webhooks.yml
  tasks/present_observability.yml
```
