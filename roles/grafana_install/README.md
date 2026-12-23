# Role: infra.automation_development_office.grafana_install

Deploy Grafana on OpenShift using the Grafana Operator, including persistent storage
mounted at `/var/lib/grafana`, admin credentials, an optional Keycloak OIDC
integration, and an OpenShift Route.
Optionally use PostgreSQL (`grafana_database_type: postgres`) instead of the default
embedded SQLite — ADO can provision an in-cluster PostgreSQL 15 Deployment or point
at an external database. Grafana 13.2.3 on OpenShift keeps bundled datasource
plugins in the image: the custom resource sets `plugins.preinstall_auto_update`
to `false`, and a leftover `copy-bundled-plugins` init container is removed.
That stops the read-only plugin rewrite and the duplicate-plugin warnings.
Datasource editor registration is not proven by this change. When `state: absent`,
the role removes the Grafana custom resource, route, and any ADO-managed
PostgreSQL resources, keeps PVC `grafana-pvc`, then waits until the Grafana
CR is gone. The Deploy Grafana
playbook uninstalls that instance and the operator before it deletes the
`grafana` namespace. It does not enable `ocp_namespace` advanced CSV cleanup.

## Role Author

- Chad Elliott
- Automation Development Office

## ✅ Role Requirements

- Red Hat OpenShift 4.x cluster with cluster-admin access
- Grafana Operator (`grafana-operator`) installed in the target namespace
- `kubernetes.core` collection installed
- Namespace, OperatorGroup, and Subscription for the Grafana Operator prepared before
  this role runs when installing from scratch

Grafana OIDC prefers `oidc.hostname` / `oidc.realm` from generate, then
`rhbk_hostname` and `rhbk_realm`. Saved RHBK configuration may supply those
values even when RHBK is not selected for the run. Leftover
`ocp_rhbk_hostname` / `ocp_rhbk_realm` from an earlier generate do not win.
The play prints the effective hostname, realm, and client ID before it
contacts Keycloak. Missing hostname, realm, or client ID stop the play at
that point. Overlay does not invent `Dev` or `rhlab` when the realm is
blank. Manual Grafana OIDC uses the pasted issuer and client secret. TLS
verification uses `oidc.verify_ssl` / `oidc.skip_tls_verify`. The OIDC job
can configure an existing Grafana without reinstalling it. After a CR patch
the role deletes Grafana pods and waits for `/api/health` before the play
returns, so a following datasource or dashboard job does not race a restart.
`oidc.client_secret` in generated vars is a vault reference
(`vault_grafana_oidc_client_secret`). The OIDC playbook loads
`vault_grafana.yml` so the role receives the resolved secret.
Grafana requests `openid profile email groups` so `oidc.role_map` can
assign Grafana roles from Keycloak group membership. The OIDC job
inspects the selected Keycloak client and reports whether the realm
`groups` client scope is already assigned. It attaches that existing
scope only when `oidc.attach_groups_scope` is true. Default is false.
Without that authorization the job stops with guidance when it can
inspect the client and groups is missing. It does not create the
Keycloak client and does not drop `groups` from the request. Manual
OIDC can run without Keycloak administrator credentials when attach is
not authorized.

Grafana Operator v5.26 creates PVC `grafana-pvc` from
`spec.persistentVolumeClaim` using `storage_class` and `storage_size`.
The operator still defaults Deployment volume `grafana-data` to
`emptyDir`. This role overrides that volume so `grafana-data` uses
`grafana-pvc` and the Grafana container mounts it at `/var/lib/grafana`.
SQLite (`grafana.db`) then survives pod replacement, OIDC, SMTP, and
repeated install. PostgreSQL keeps the database on `grafana-postgres`;
the Grafana data PVC still holds plugins, sessions, and local files.
A compatible existing `grafana-pvc` is reused. An incompatible claim
stops the play. ADO does not delete `grafana-pvc` and does not shrink it.
Install Grafana reconciles an existing instance: the operator, namespace,
Grafana CR, PVC, and Route are reused when they already exist. A Grafana
pod that is restarting is waited on until it is Running.
When the live Deployment still uses `emptyDir` at `/var/lib/grafana`,
the role inspects that directory. If there is no data to preserve, it
remounts the volume onto `grafana-pvc`. If data is present, including
SQLite `grafana.db` and WAL files, ADO copies a consistent backup onto
the PVC, verifies the destination, remounts Grafana, waits for
`/api/health`, and checks the migrated database. The helper pod uses
the Grafana process UID and the Grafana pod `fsGroup`, with
restricted-v2 `seccompProfile: RuntimeDefault`. A leftover helper
from a failed copy is removed before the next attempt. Interrupted
copies resume from a marker on the PVC. Unrelated PVC contents are
not overwritten. The existence of SQLite alone is not a failure.
Uninstall removes the Grafana CR owner
reference from `grafana-pvc` so deleting the CR does not
garbage-collect the database.

Grafana v5 `spec.ingress` has `metadata` and `spec` only. This role
does not set `spec.ingress.enabled`. Exposure stays on the ADO
OpenShift Route.

The Grafana pod runs as `grafana-sa` under OpenShift `restricted-v2`.
The operator already sets a restricted container security context and
does not require UID 472. This role does not create privileged or
anyuid SCC RoleBindings by default. Set
`grafana_install_grant_elevated_scc: true` only when a PVC permission
failure requires anyuid. privileged SCC is never granted. Existing
RoleBindings from an earlier install are left in place.

## 📦 Role Variables

| Variable | Description | Required | Default |
| --- | --- | --- | --- |
| `name_space` | Target OpenShift namespace where Grafana is deployed. | ✅ | — |
| `state` | `present` to install or `absent` to uninstall Grafana. | ❌ | `present` |
| `grafana_install_hostname` | Hostname used for the Grafana Route and server config. | ✅ | — |
| `grafana_install_admin_user` | Grafana admin username. | ✅ | — |
| `grafana_install_admin_password` | Grafana admin password. | ✅ | — |
| `storage_size` | PVC size for Grafana persistence (`grafana-pvc`). | ✅ | — |
| `storage_class` | Storage class for the Grafana PVC. | ✅ | — |
| `grafana_install_data_pvc_name` | PVC mounted as Grafana data. | ❌ | `grafana-pvc` |
| `grafana_install_data_volume_name` | Deployment volume name overridden to the PVC. | ❌ | `grafana-data` |
| `grafana_install_data_mount_path` | Grafana data directory. | ❌ | `/var/lib/grafana` |
| `grafana_install_grant_elevated_scc` | When `true`, grant `grafana-sa` anyuid. Default keeps `restricted-v2`. privileged SCC is never granted. | ❌ | `false` |
| `oidc.attach_groups_scope` | When `true`, attach the existing realm `groups` client scope to the selected Keycloak client if it is missing. Default leaves Keycloak unchanged. | ❌ | `false` |
| `grafana_database_type` | `sqlite` (default) or `postgres`. | ❌ | `sqlite` |
| `grafana_database_provision` | When postgres: create in-cluster PostgreSQL (default `true`). Set `false` for external DB. | ❌ | `true` |
| `grafana_postgres_storage_class` | Storage class for ADO-managed PostgreSQL PVC (falls back to `storage_class`). | ❌ | — |
| `grafana_postgres_storage_size` | PostgreSQL PVC size. | ❌ | `5Gi` |
| `grafana_postgres_image` | PostgreSQL container image. | ❌ | `registry.redhat.io/rhel9/postgresql-15:latest` |
| `grafana_postgres_database` / `grafana_postgres_user` | DB name and user. | ❌ | `grafana` |
| `grafana_postgres_password` | Password (generated into Secret when empty on provision). Required for external. | ❌ | generated |
| `grafana_install_postgres_reset_data` | When `true`, delete `grafana-postgres` Deployment+PVC before recreate (wipes DB). Use after CrashLoopBackOff on NFS. | ❌ | `false` |
| `grafana_postgres_host` | External host:port when `grafana_database_provision=false`. | ❌ | — |
| `grafana_postgres_ssl_mode` | Grafana `database.ssl_mode`. | ❌ | `disable` |
| `grafana_install_validate_certs` | Validate TLS when checking `/api/health`. | ❌ | `false` |
| `grafana_install_plugins_preinstall_auto_update` | Grafana `plugins.preinstall_auto_update`. `false` stops Grafana 13 from rewriting bundled plugins on the read-only image path. | ❌ | `false` |
| `grafana_install_memory_request` | Memory request for the Grafana container. | ❌ | `512Mi` |
| `grafana_install_memory_limit` | Memory limit for the Grafana container. | ❌ | `2Gi` |
| `grafana_install_cpu_request` | CPU request for the Grafana container. | ❌ | `100m` |
| `grafana_install_replicas` | Grafana CR `spec.deployment.spec.replicas`. Preflight Replicas maps to this (`grafana_replicas`). | ❌ | `1` |
| `grafana_install_readiness_timeout_seconds` | Seconds `/api/health` may take before the readiness probe fails. | ❌ | `10` |
| `grafana_install_readiness_failure_threshold` | Consecutive readiness failures before the pod is NotReady. | ❌ | `3` |
| `grafana_install_cr_delete_retries` | Times to wait for the Grafana CR to disappear on `state: absent`. | ❌ | `36` |
| `grafana_install_cr_delete_delay` | Seconds between Grafana CR delete waits. | ❌ | `5` |
| `grafana_install_removed_init_containers` | Init container names removed from the Grafana CR and Deployment when present. | ❌ | `copy-bundled-plugins` |
| `grafana_install_route_name` | OpenShift Route name for Grafana. | ❌ | `grafana` |
| `grafana_install_route_backend_svc` | Backend service name for the Route. | ❌ | `grafana-service` |
| `grafana_install_route_tls_termination` | Route TLS termination mode. | ❌ | `edge` |
| `route_insecure_edge_policy` | Route `insecureEdgeTerminationPolicy` value. | ❌ | `Redirect` |
| `oidc` | Optional Keycloak OIDC settings (`enabled`, `client_id`, `role_map`, `verify_ssl`, `ca_pem`, etc.). Explicit `enabled: false` skips OIDC secret retrieval and the Grafana CR OAuth patch. When `rhbk_hostname` / `rhbk_realm` are set, leftover `ocp_rhbk_*` and a leftover issuer do not win. TLS verification prefers `oidc.verify_ssl` / `grafana_install_oidc_verify_ssl`, then falls back to `ocp_rhbk_verify_ssl` (unset means verify). For a private-CA Keycloak set `oidc.ca_pem` (or `grafana_install_oidc_ca_pem`); the role publishes ConfigMap `grafana-oidc-ca`, sets `auth.generic_oauth.tls_client_ca` to `/etc/grafana/oidc-ca/ca.crt`, and json-patches the Grafana CR to mount that ConfigMap on the `grafana` container without replacing existing volumes or mounts. Verification stays on. Do not disable TLS verification to work around a private CA. Mapping method is OpenShift-only. | ❌ | — |
| `grafana_install_scope` | `install` (operator+CR), `oidc`, or `email` configure-only patch. | ❌ | `install` |
| `grafana_install_include_oidc` | Apply OIDC during install scope (usually false; use OIDC JT). | ❌ | `oidc.enabled` |
| `grafana_install_include_email` | Apply SMTP during install scope (usually false; use Email JT). | ❌ | `grafana_email.enabled` |
| `grafana_install_bearer_token` | Output fact: Prometheus bearer token set by the role. | ❌ | set by role |

### Auth via environment

Set kube auth via environment before running Molecule or playbooks:

```bash
export K8S_AUTH_HOST="https://api.ocp.example:6443"
export K8S_AUTH_API_KEY="..."
export K8S_AUTH_VERIFY_SSL="no"
```

## 🚀 Role Usage

```yaml
- name: Deploy Grafana using Operator
  hosts: localhost
  gather_facts: false
  vars:
    name_space: grafana
    grafana_install_hostname: grafana.apps.example.com
    grafana_install_admin_user: admin
    grafana_install_admin_password: supersecret
    storage_size: 5Gi
    storage_class: synology-iscsi-storage
    # Optional PostgreSQL (default is sqlite):
    # grafana_database_type: postgres
    # grafana_database_provision: true
    # grafana_postgres_storage_class: synology-iscsi-storage
    state: present
  roles:
    - role: infra.automation_development_office.grafana_install

- name: Delete Grafana using Operator
  hosts: localhost
  gather_facts: false
  vars:
    name_space: grafana
    state: absent
  roles:
    - role: infra.automation_development_office.grafana_install
```

## 🧪 Role Molecule Testing

This role uses an extension-level integration scenario:

- `extensions/molecule/integration_grafana_install/molecule.yml`

Shared playbooks are located at:

- `extensions/molecule/utils/playbooks/grafana_install_prepare.yml`
- `extensions/molecule/utils/playbooks/grafana_install_converge.yml`
- `extensions/molecule/utils/playbooks/grafana_install_verify.yml`
- `extensions/molecule/utils/playbooks/grafana_install_destroy.yml`

Run from `extensions/molecule`:

```bash
molecule test -s integration_grafana_install
```

Converge is mock-safe by default for CI. Set `GRAFANA_INSTALL_ENABLE_LIVE_CHECKS=true`
and export `K8S_AUTH_*` plus Grafana variables for cluster integration.

A legacy role-local scenario remains at `roles/grafana_install/molecule/default` for
manual OpenShift testing with dependent `ado.openshift.*` roles.

## 📁 Role Structure

```text
grafana_install/
├── defaults/
│   └── main.yml
├── handlers/
│   └── main.yml
├── meta/
│   └── main.yml
├── README.md
├── tasks/
│   ├── main.yml
│   ├── configure-grafana-oidc.yml
│   ├── build-grafana-oidc-config.yml
│   ├── install-grafana-operator.yml
│   ├── ensure-grafana-persistence.yml
│   ├── migrate-grafana-emptydir.yml
│   ├── ensure-grafana-oidc-groups-scope.yml
│   ├── wait-grafana-api-ready.yml
│   ├── patch-grafana-cr-config.yml
│   ├── provision-grafana-postgres.yml
│   ├── resolve-external-postgres.yml
│   └── delete-grafana-operator.yml
├── tests/
│   ├── inventory
│   └── test.yml
└── vars/
    └── main.yml
```
