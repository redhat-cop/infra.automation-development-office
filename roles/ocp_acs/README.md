# Role: infra.automation_development_office.ocp_acs

Install RHACS Central on OpenShift after the Central CRD is Established and the Central API is discoverable.

## Role Author

Automation Development Office

## ✅ Role Requirements

- Ansible Core
- Required collections listed in `collections/requirements.yml`
- OpenShift credentials (`K8S_AUTH_HOST` / `K8S_AUTH_API_KEY`, or `host` / `token`)
- RHACS operator subscribed in the operator namespace. The ACS deploy playbook runs `ocp_operator_subscription` and `ocp_wait_operator` before this role.

## 📦 Role Variables

| Variable | Description |
|----------|-------------|
| `ocp_acs_namespace` | Operand namespace for Central. Must not be `openshift-operators` or another `openshift-*` namespace. Default `stackrox`. |
| `ocp_acs_admin_password` | Central admin password. Required, single line. No default. |
| `ocp_acs_admin_password_secret` | Secret that stores the plaintext `password` key. Default `central-admin-htpasswd`. |
| `ocp_acs_central_name` | Central CR name. Default `central`. |
| `ocp_acs_reinstall` | When true, delete Central, route, DB, and related PVCs before install. Default false. |
| `ocp_acs_central_crd_name` | CRD that must exist before operand resources. Default `centrals.platform.stackrox.io`. |
| `ocp_acs_central_api_group` | Central API group. Default `platform.stackrox.io`. |
| `ocp_acs_central_api_version` | Central API version that must be served. Default `v1alpha1`. |
| `operator_install_timeout` | Seconds to wait for the Central CRD and API. Default `900`. |
| `operator_poll_interval` | Seconds between CRD and API polls. Default `10`. |
| `operator_namespace` | Namespace used for Subscription / CSV / operator Deployment diagnostics. |
| `ocp_acs_wait_retries` | Additional polls after the first Central/central-db check. Default `18` (19 attempts). |
| `ocp_acs_wait_delay` | Seconds between those polls. Default `10`. |
| `storage` / `storage_class` / `ocp_acs_storage_class` | StorageClass for Central PVCs. When unset, existing claims keep their class. |

## 🚀 Role Usage

Wait for the operator first, then install Central:

```yaml
- name: Deploy RHACS
  hosts: localhost
  gather_facts: false
  roles:
    - role: infra.automation_development_office.ocp_operator_subscription
    - role: infra.automation_development_office.ocp_wait_operator
    - role: infra.automation_development_office.ocp_acs
```

The role waits until `centrals.platform.stackrox.io` exists, `Established` is True, `v1alpha1` is served, and `kind: Central` is discoverable. Only then does it create the operand namespace, PVCs, admin secret, and Central CR. After the CR exists, the role polls Central status conditions and central-db readiness. `Progressing=True` with reason `Reconciling` is normal. `Tainted=True`, reason `UnsafeRBAC`, or `Irreconcilable=True` fail immediately with the operator message. The role does not change cluster RBAC or bypass RHACS unsafe-RBAC protection. Existing PVCs and the admin secret are reused on retry when `ocp_acs_reinstall` is false.

## 🧪 Role Molecule Testing

No Molecule scenario is published for this role. Sequencing is covered by unit tests that render the CRD wait expression, classify Central conditions, and inspect the generated ACS playbook.

```bash
pytest tests/unit/roles/test_ocp_acs_central_crd_wait.py
pytest tests/unit/roles/test_ocp_acs_central_reconcile_wait.py
pytest tests/unit/bootstrap/test_acs_operator_readiness_playbook.py
```

## 📁 Role Structure

```text
roles/ocp_acs/
  README.md
  defaults/
  handlers/
  meta/
  tasks/
  tests/
  vars/
```
