# Role: infra.automation_development_office.gitlab_install

Install and configure GitLab on OpenShift using the GitLab Operator and Custom Resource (CR).

- Creates Kubernetes Secrets for TLS, root password, and Postgres credentials
- Provisions dedicated in-cluster PostgreSQL (RHEL `postgresql-15`, Grafana-style Deployment + PVC). `anyuid` is bound only to that Postgres ServiceAccount.
- Deploys the GitLab Operator CR with required references and settings
- Supports idempotent updates and safe deletion
- On `state=present`, force-deletes GitLab pods that are Terminating on NotReady/unreachable nodes so PostgreSQL and webservice can reschedule
- Uses **Ansible Vault** for storing sensitive secrets (root and DB passwords)

---

## Role Author

- Chad Elliott (<chelliot@redhat.com>)
- Automation Development Office

---

## ✅ Role Requirements

- OpenShift API reachable with auth (`K8S_AUTH_*` env vars or module params)
- Collections:
  - `kubernetes.core`
- GitLab Operator installed and CRDs available in the target cluster
- Secrets managed with Ansible Vault
- Optional CLIs for verification: `oc`, `kubectl`, `jq`

---

## 📦 Role Variables

| Variable | Description |
|----------|-------------|
| `state` | Desired state (`present` to install, `absent` to remove). Default: `present`. |
| `name_space` | Namespace to deploy GitLab and all resources. **Required.** |
| `gitlab_install_validate_certs` | TLS verification for k8s modules. Default: `false`. |
| `gitlab_install_hostname` | Hostname for GitLab (used in Route/service). **Required when `state` is `present`.** |
| `gitlab_install_storage_size` | Size for GitLab persistent volume. **Required when `state` is `present`.** |
| `gitlab_install_storage_class` | StorageClass for GitLab persistent volume. **Required when `state` is `present`.** |
| `gitlab_install_tls_crt` | TLS certificate for HTTPS endpoint. **Required when `state` is `present`.** |
| `gitlab_install_tls_key` | TLS private key for HTTPS endpoint. **Required when `state` is `present`.** |
| `gitlab_install_admin_user` | GitLab DB/Postgres admin username. Default: `admin`. |
| `gitlab_install_admin_password` | GitLab DB/Postgres admin password. **Required when `state` is `present`.** |
| `gitlab_install_root_password` | GitLab root (web UI) password. **Required when `state` is `present`.** |
| `gitlab_install_chart_version` | GitLab chart version for the operator CR. Default: `auto`. Automatic mode selects the newest version supported by the installed GitLab Operator. An explicit version is validated before dependencies are created. An existing GitLab keeps its installed chart version. |
| `gitlab_install_database_provision` | Provision ADO-managed PostgreSQL (`gitlab-postgresql`). Default: `true`. Set `false` and set `gitlab_install_postgres_host` for an external database. |
| `gitlab_install_postgres_image` | PostgreSQL container image. Default: `registry.redhat.io/rhel9/postgresql-15:latest`. |
| `gitlab_install_postgres_storage_size` | PVC size for dedicated PostgreSQL. Default: `10Gi`. |
| `gitlab_install_postgres_storage_class` | StorageClass for dedicated PostgreSQL. Falls back to `gitlab_install_storage_class` / `storage_class`. |
| `gitlab_install_postgres_host` | External PostgreSQL host when `gitlab_install_database_provision` is `false`. |
| `gitlab_install_postgres_password` | Optional PostgreSQL password. Reused from Secret `gitlab-db-secret` on reruns; generated when empty. |
| `gitlab_install_postgres_reset_data` | When `true`, delete the `gitlab-postgresql` Deployment and PVC before recreate (wipes DB). Use after CrashLoopBackOff from a bad volume. Default: `false`. |
| `gitlab_install_recover_stuck_pods` | When `true` (default), force-delete GitLab pods that are Terminating on NotReady or unreachable nodes so StatefulSets can reschedule. Set `false` to skip. |

### Auth via environment (optional)

Set kube auth via environment before running Molecule or playbooks:

```bash
export K8S_AUTH_HOST="https://api.ocp.example:6443"
export K8S_AUTH_API_KEY="…"
export K8S_AUTH_VERIFY_SSL="no"
```

> **Notes**
> - Passwords should be stored in Ansible Vault (`group_vars/all/vault.yml` or similar)
> - TLS data should be provided as variables or loaded from files

---

## 🚀 Role Usage

### Minimal install

```yaml
- hosts: localhost
  gather_facts: false
  vars_files:
    - group_vars/all/vault.yml
  vars:
    name_space: gitlab
    gitlab_install_hostname: "gitlab.apps.example.com"
    gitlab_install_storage_size: "20Gi"
    gitlab_install_storage_class: "gp2-csi"
    gitlab_install_tls_crt: "{{ lookup('file', 'files/gitlab.crt') }}"
    gitlab_install_tls_key: "{{ lookup('file', 'files/gitlab.key') }}"
  roles:
    - role: infra.automation_development_office.gitlab_install
```

### Vaulted secrets

```yaml
# group_vars/all/vault.yml (encrypted with ansible-vault)
gitlab_install_admin_user: admin
gitlab_install_admin_password: !vault |
  $ANSIBLE_VAULT;1.1;AES256
  ...encrypted data...
gitlab_install_root_password: !vault |
  $ANSIBLE_VAULT;1.1;AES256
  ...encrypted data...
```

### Uninstall

```yaml
- hosts: localhost
  gather_facts: false
  vars:
    name_space: gitlab
    state: absent
  roles:
    - role: infra.automation_development_office.gitlab_install
```

---

### Behavior Notes

- All referenced secrets and config are created before the Custom Resource.
- After the operator is ready, and before PostgreSQL, Redis, or object storage are created, the role resolves `gitlab_install_chart_version`. `auto` reads the supported versions from the GitLab admission webhook with a server-side dry run. The CRD schema does not list those versions. Discovery uses the configured OpenShift API and does not require public internet access.
- An explicit chart version must be one the installed operator supports. If discovery cannot determine the supported versions, the role fails instead of guessing.
- An existing GitLab custom resource keeps its installed chart version. ADO does not upgrade or downgrade that instance during install.
- Chart 10+ always uses dedicated PostgreSQL. New installs get a Grafana-style RHEL PostgreSQL Deployment; an existing `gitlab-postgresql` StatefulSet is left in place.
- The operator CR is updated if settings change.
- Passwords are **never logged** (`no_log: true`).
- For deletion, the role removes the GitLab CR, PostgreSQL resources, and secrets.
- A worker that goes NotReady leaves GitLab PostgreSQL (and other pods) Terminating until the kubelet confirms delete. `gitlab_install_recover_stuck_pods` force-deletes those pods so the StatefulSet can start on a healthy node. This does not reboot the dead worker.

---

## 🧪 Role Molecule Testing

The Molecule scenario lives at `extensions/molecule/gitlab_install`.

CI runs the `verify` stage to validate this README and role layout. Full cluster
integration (converge, idempotence, destroy) requires OpenShift credentials via
`K8S_AUTH_*` environment variables.

Run from the extensions Molecule directory:

```bash
cd extensions/molecule
ln -sfn . molecule
molecule test -s gitlab_install
```

For full integration against a cluster:

```bash
export K8S_AUTH_HOST="https://api.ocp.example:6443"
export K8S_AUTH_API_KEY="..."
export K8S_AUTH_VERIFY_SSL="no"
molecule converge -s gitlab_install
molecule idempotence -s gitlab_install
molecule verify -s gitlab_install
molecule destroy -s gitlab_install
```

---

## 📁 Role Structure

```text
gitlab_install/
├── defaults/
│   └── main.yml
├── handlers/
│   └── main.yml
├── meta/
│   ├── argument_specs.yml
│   └── main.yml
├── README.md
├── tasks/
│   ├── delete-gitlab-operator.yml
│   ├── install-gitlab-external-deps.yml
│   ├── install-gitlab-operator.yml
│   ├── resolve-gitlab-chart-version.yml
│   ├── provision-gitlab-postgres.yml
│   ├── recover-stuck-pods.yml
│   └── main.yml
├── tests/
│   ├── inventory
│   └── test.yml
└── vars/
    └── main.yml
```

The default chart version is `auto`. The role selects a version supported by the installed GitLab Operator. An explicit `gitlab_install_chart_version` remains authoritative only when that operator supports it. An installed GitLab keeps its current chart version.
