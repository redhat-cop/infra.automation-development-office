# Role: infra.automation_development_office.gitlab_install

Install and configure GitLab on OpenShift using the GitLab Operator and Custom Resource (CR).

- Resolves a chart version supported by the installed operator
- Requires an explicit object storage choice for new chart 10 installs
- Provisions managed PostgreSQL, Redis, and optional dedicated object storage with PVCs
- Creates independently generated dependency Secrets and never reuses the GitLab root password
- Writes a CRD-valid GitLab CR with Helm chart values
- Defaults TLS to the OpenShift ingress certificate and can use cert-manager, an existing TLS Secret, or a manual certificate
- Preserves existing chart versions, PVCs, Secrets, and endpoints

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
- A StorageClass suitable for Gitaly persistent data
- Secrets managed with Ansible Vault
- Optional CLIs for verification: `oc`, `kubectl`, `jq`

---

## 📦 Role Variables

| Variable | Description |
|----------|-------------|
| `state` | Desired state (`present` to install, `absent` to remove). Default: `present`. |
| `name_space` | Namespace to deploy GitLab and all resources. **Required.** |
| `gitlab_install_validate_certs` | TLS verification for k8s modules. Default: `false`. |
| `gitlab_install_hostname` | Hostname for GitLab. **Required when `state` is `present`.** |
| `gitlab_install_root_password` | GitLab root (web UI) password. **Required when `state` is `present`.** |
| `gitlab_install_chart_version` | GitLab chart version. Default: `auto`. Existing GitLab keeps its installed chart version. |
| `gitlab_install_storage_class` | StorageClass for GitLab persistent data. When empty, the role uses the existing GitLab class or the single cluster default. |
| `gitlab_install_storage_size` | Gitaly persistent volume size. Default: `50Gi`. |
| `gitlab_install_object_storage_mode` | `dedicated` or `external`. Required for new chart 10 installs. |
| `gitlab_install_object_storage_endpoint` | Existing S3-compatible endpoint when mode is `external`. |
| `gitlab_install_object_storage_access_key` | Existing S3 access key. Stored in a Secret. |
| `gitlab_install_object_storage_secret_key` | Existing S3 secret key. Stored in a Secret. |
| `gitlab_install_object_storage_create_buckets` | Create missing buckets on existing S3. Default: `false`. Dedicated storage always creates required buckets. |
| `gitlab_install_object_storage_image` | Dedicated object storage image. Default: `quay.io/minio/minio:RELEASE.2024-12-18T13-15-44Z`. Override with a mirrored pin when required. The default MinIO tag could not be pulled from this development environment and must be verified or mirrored before a disconnected install. |
| `gitlab_install_bucket_job_image` | Image for the bucket helper Job. Default: `registry.access.redhat.com/ubi9/python-311:1`. |
| `gitlab_install_database_provision` | Provision ADO-managed PostgreSQL. Default: `true`. |
| `gitlab_install_postgres_host` | External PostgreSQL host when managed PostgreSQL is disabled. |
| `gitlab_install_postgres_password` | Optional PostgreSQL password. Reused from Secret `gitlab-db-secret` on reruns; generated when empty. |
| `gitlab_install_postgres_image` | PostgreSQL container image. Default: `registry.redhat.io/rhel9/postgresql-15:latest`. |
| `gitlab_install_postgres_storage_size` | PVC size for dedicated PostgreSQL. Default: `10Gi`. |
| `gitlab_install_redis_provision` | Provision ADO-managed Redis. Default: `true`. |
| `gitlab_install_redis_host` | External Redis host when managed Redis is disabled. |
| `gitlab_install_redis_image` | Redis container image. Default: `registry.redhat.io/rhel9/redis-7:latest`. |
| `gitlab_install_redis_storage_size` | PVC size for dedicated Redis. Default: `8Gi`. |
| `gitlab_install_tls_mode` | `edge`, `cert_manager`, `existing_secret`, or `manual`. Default: `edge`. |
| `gitlab_install_tls_issuer_name` | cert-manager Issuer or ClusterIssuer name. Required only for `cert_manager`. |
| `gitlab_install_tls_issuer_kind` | `Issuer` or `ClusterIssuer`. Default: `ClusterIssuer`. |
| `gitlab_install_tls_secret_name` | Existing TLS Secret name. Required only for `existing_secret`. |
| `gitlab_install_tls_crt` | Manual certificate PEM. Required only for `manual`. |
| `gitlab_install_tls_key` | Manual private key PEM. Required only for `manual`. |
| `gitlab_install_disconnected` | When `true`, public dependency images must be overridden with mirrored pins. Default: `false`. |
| `gitlab_install_recover_stuck_pods` | When `true`, force-delete GitLab pods that are Terminating on NotReady nodes. Default: `false`. Set only when recovery is explicitly authorized. |
| `gitlab_install_postgres_reset_data` | When `true`, delete the `gitlab-postgresql` Deployment and PVC before recreate. Default: `false`. |

### Auth via environment (optional)

Set kube auth via environment before running Molecule or playbooks:

```bash
export K8S_AUTH_HOST="https://api.ocp.example:6443"
export K8S_AUTH_API_KEY="…"
export K8S_AUTH_VERIFY_SSL="no"
```

---

## 🚀 Role Usage

### Standard OpenShift install

```yaml
- hosts: localhost
  gather_facts: false
  vars:
    name_space: gitlab-system
    gitlab_install_hostname: "gitlab.apps.example.com"
    gitlab_install_root_password: "{{ vault_gitlab_root_password }}"
    gitlab_install_object_storage_mode: dedicated
    gitlab_install_tls_mode: edge
    gitlab_install_chart_version: auto
  roles:
    - role: infra.automation_development_office.gitlab_install
```

### Existing S3-compatible storage

```yaml
- hosts: localhost
  gather_facts: false
  vars:
    name_space: gitlab-system
    gitlab_install_hostname: "gitlab.apps.example.com"
    gitlab_install_root_password: "{{ vault_gitlab_root_password }}"
    gitlab_install_object_storage_mode: external
    gitlab_install_object_storage_endpoint: "s3.example.com"
    gitlab_install_object_storage_access_key: "{{ vault_gitlab_object_storage_access_key }}"
    gitlab_install_object_storage_secret_key: "{{ vault_gitlab_object_storage_secret_key }}"
    gitlab_install_object_storage_create_buckets: false
  roles:
    - role: infra.automation_development_office.gitlab_install
```

### Uninstall

```yaml
- hosts: localhost
  gather_facts: false
  vars:
    name_space: gitlab-system
    state: absent
  roles:
    - role: infra.automation_development_office.gitlab_install
```

---

### Behavior Notes

- Chart discovery runs after the operator is ready and before dependencies are created.
- Current GitLab Operator CRDs accept `spec.chart.version` and free-form `spec.chart.values`. The role validates chart values separately from CRD admission.
- Chart 10 requires PostgreSQL, Redis, and object storage. Managed services are the default.
- Persistent GitLab data uses PVCs. The role fails if an existing Redis or object storage Deployment still uses `emptyDir`.
- Dedicated object storage creates the GitLab buckets. Existing S3 creates buckets only when authorized.
- TLS mode `edge` uses the OpenShift ingress certificate. Other modes create or reuse a Secret and then configure the Route. A Secret alone does not configure the Route.
- Disconnected installs must supply mirrored operator, chart, and workload images. Configurable image variables do not by themselves make the install disconnected-ready.
- Existing chart versions, PVCs, Secrets, and endpoints are preserved. Requested changes that need a data migration fail with a clear message.
- Using AAP and Without AAP run this same role from `ado-deploy-and-configure-bootstrap.yml`.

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
├── files/
│   └── ensure_gitlab_buckets.py
├── handlers/
│   └── main.yml
├── meta/
│   └── main.yml
├── README.md
├── tasks/
│   ├── configure-gitlab-tls.yml
│   ├── delete-gitlab-operator.yml
│   ├── ensure-gitlab-buckets.yml
│   ├── install-gitlab-external-deps.yml
│   ├── install-gitlab-operator.yml
│   ├── main.yml
│   ├── provision-gitlab-object-storage.yml
│   ├── provision-gitlab-postgres.yml
│   ├── provision-gitlab-redis.yml
│   ├── recover-stuck-pods.yml
│   ├── resolve-gitlab-chart-version.yml
│   ├── resolve-gitlab-install-contract.yml
│   └── wait-gitlab-ready.yml
└── vars/
    └── main.yml
```
