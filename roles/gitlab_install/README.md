# Role: infra.automation_development_office.gitlab_install

Install and configure GitLab on OpenShift using the GitLab Operator and Custom Resource (CR).

- Selects or pins a GitLab Operator version from the cluster catalogs
- Resolves a chart version supported by the installed operator
- Connects new installs to existing S3-compatible object storage
- Provisions managed PostgreSQL and Redis with PVCs
- Tunes managed PostgreSQL for GitLab and verifies the effective settings
- Waits for database migrations and application workloads, and reports migration errors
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
- An existing S3-compatible object storage service for new installs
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
| `gitlab_install_root_password` | Initial GitLab root (web UI) password. **Required when `state` is `present`.** Reruns never change it. |
| `gitlab_install_operator_requested_version` | `latest`, or an operator version such as `3.0.0` to pin. Default: `latest`. |
| `gitlab_install_operator_catalog` | CatalogSource for the operator. Empty uses `certified-operators`, or the only catalog that offers GitLab. |
| `gitlab_install_operator_channel` | Operator channel. Empty uses `stable`, or the catalog default. |
| `gitlab_install_operator_only` | Stop the generated playbook after the operator is ready and report supported charts. Default: `false`. |
| `gitlab_install_chart_version` | GitLab chart version. Default: `auto`. Existing GitLab keeps its installed chart version. |
| `gitlab_install_storage_class` | StorageClass for Gitaly. NFS is refused by default. When empty, the role uses the existing GitLab class, the class of the existing Gitaly PVC, or the single cluster default. |
| `gitlab_install_allow_unsupported_nfs` | Accept an NFS StorageClass for Gitaly. Default: `false`. Preflight sets it from **Allow NFS for Gitaly** (`component_config.gitlab.allow_unsupported_nfs`). |
| `gitlab_install_storage_size` | Gitaly persistent volume size. Default: `50Gi`. |
| `gitlab_install_object_storage_endpoint` | Full URL of an existing S3-compatible service, such as `https://s3.example.com`. Required for new installs. Leave empty on reruns to keep the installed connection. |
| `gitlab_install_object_storage_access_key` | S3 access key. Stored in a Secret. |
| `gitlab_install_object_storage_secret_key` | S3 secret key. Stored in a Secret. |
| `gitlab_install_object_storage_region` | S3 region. Default: `us-east-1`. |
| `gitlab_install_object_storage_path_style` | Use path-style addressing. Set `false` for virtual-hosted addressing. Default: `true`. |
| `gitlab_install_object_storage_tls_verify` | Verify the S3 certificate. `false` skips verification for the bucket check, registry, and backups only. Default: `true`. |
| `gitlab_install_object_storage_ca_cert` | PEM CA certificate trusted for the S3 connection. Default: empty. |
| `gitlab_install_object_storage_buckets` | Optional bucket name overrides keyed by `artifacts`, `lfs`, `uploads`, `packages`, `registry`, `backups`, and `tmp`. |
| `gitlab_install_object_storage_create_buckets` | Create missing buckets. Default: `false`. |
| `gitlab_install_object_storage_keep_existing` | Keep the installed GitLab connection and fail when none exists. Default: `false`. |
| `gitlab_install_object_storage_replacement` | `replace` authorizes switching an unused installation to the given S3 settings. `review` keeps those settings without applying them. Default: empty. |
| `gitlab_install_object_storage_port` / `gitlab_install_object_storage_tls` | Used only for older configurations whose endpoint has no `http://` or `https://`. Defaults: `9000`, `false`. |
| `gitlab_install_bucket_job_image` | Image for the bucket helper Job. Default: `registry.access.redhat.com/ubi9/python-311:1`. |
| `gitlab_install_database_provision` | Provision ADO-managed PostgreSQL. Default: `true`. |
| `gitlab_install_postgres_host` | External PostgreSQL `host` or `host:port` when managed PostgreSQL is disabled. |
| `gitlab_install_postgres_password` | PostgreSQL password. Optional and generated when empty for managed PostgreSQL; required for a new external connection. Reruns keep Secret `gitlab-db-secret`. |
| `gitlab_install_postgres_image` | PostgreSQL container image. Empty (default) selects a pinned image for the chart: PostgreSQL 16 for 9.x, PostgreSQL 18 for 10.x. |
| `gitlab_install_postgres_storage_class` | StorageClass for dedicated PostgreSQL. Empty uses `gitlab_install_storage_class`. |
| `gitlab_install_postgres_storage_size` | PVC size for dedicated PostgreSQL. Default: `10Gi`. |
| `gitlab_install_postgres_memory_request` | Memory request for managed PostgreSQL, such as `8Gi`. Empty keeps the existing request, or uses `4Gi`. |
| `gitlab_install_postgres_memory_limit` | Memory limit for managed PostgreSQL. Empty keeps the existing limit, or sets none. |
| `gitlab_install_postgres_settings` | Overrides for tuned PostgreSQL settings, such as `{max_locks_per_transaction: 512}`. Default: `{}`. |
| `gitlab_install_redis_provision` | Provision ADO-managed Redis. Default: `true`. |
| `gitlab_install_redis_host` | External Redis host when managed Redis is disabled. |
| `gitlab_install_redis_image` | Redis container image. Default: `registry.redhat.io/rhel9/redis-7:latest`. |
| `gitlab_install_redis_storage_class` | StorageClass for dedicated Redis. Empty uses `gitlab_install_storage_class`. |
| `gitlab_install_redis_storage_size` | PVC size for dedicated Redis. Default: `8Gi`. |
| `gitlab_install_tls_mode` | `edge`, `cert_manager`, `existing_secret`, or `manual`. Default: `edge`. |
| `gitlab_install_tls_issuer_name` | cert-manager Issuer or ClusterIssuer name. Required only for `cert_manager`. |
| `gitlab_install_tls_issuer_kind` | `Issuer` or `ClusterIssuer`. Default: `ClusterIssuer`. |
| `gitlab_install_tls_secret_name` | Existing TLS Secret name. Required only for `existing_secret`. |
| `gitlab_install_tls_crt` | Manual certificate PEM. Required only for `manual`. |
| `gitlab_install_tls_key` | Manual private key PEM. Required only for `manual`. |
| `gitlab_install_ready_retries` / `gitlab_install_ready_delay` | Number of checks and seconds between them while waiting for GitLab. Defaults: `360` and `15` (90 minutes). Operator installation uses at most 60 checks. |
| `gitlab_install_migration_max_failures` | Stop waiting after this many failed migration attempts. `0` waits until the Job ends. Default: `3`. |
| `gitlab_install_disconnected` | When `true`, public dependency images must be overridden with mirrored pins. Default: `false`. |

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
    gitlab_install_object_storage_endpoint: "https://s3.example.com"
    gitlab_install_object_storage_access_key: "{{ vault_gitlab_object_storage_access_key }}"
    gitlab_install_object_storage_secret_key: "{{ vault_gitlab_object_storage_secret_key }}"
    gitlab_install_object_storage_create_buckets: false
    gitlab_install_tls_mode: edge
    gitlab_install_chart_version: auto
  roles:
    - role: infra.automation_development_office.gitlab_install
```

### Pin an operator and install only the operator

The operator settings apply to the generated playbook:

```bash
ansible-playbook playbooks/gitlab/ado-deploy-and-configure-bootstrap.yml \
  -e env=dev -e state=present \
  -e gitlab_install_operator_requested_version=3.0.0 \
  -e gitlab_install_operator_only=true
```

### Adjust PostgreSQL tuning

Keep these values in `group_vars/all/<env>/vars_gitlab.yml` or pass them on every run.
A run without `gitlab_install_postgres_settings` returns to the calculated settings.

```yaml
gitlab_install_postgres_memory_request: 8Gi
gitlab_install_postgres_memory_limit: 8Gi
gitlab_install_postgres_settings:
  max_locks_per_transaction: 512
  work_mem: 16MB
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

- Operator versions come only from the `PackageManifest` entries on the configured cluster, including mirrored catalogs in disconnected environments. An unavailable version fails before anything is created.
- `latest` keeps the shared subscription behavior with automatic approval. An explicit version creates a subscription with `startingCSV` and manual approval. The role approves only that subscription's InstallPlan, and only when it installs just the requested GitLab CSV. Later upgrades stay pending until an administrator approves them.
- An existing GitLab subscription, operator, and OperatorGroup are left unchanged. Requesting a different version, catalog, or channel fails.
- Operator and chart versions are independent. One operator can support both 9.x and 10.x charts. The catalog's `alm-examples` names one example chart only; the installed operator's admission webhook is the verified list.
- An operator-only run creates no PostgreSQL, Redis, object storage settings, GitLab CR, or Route, and needs no application settings. Set `gitlab_install_operator_only` to `false` and rerun to finish.
- GitLab's operator bundle describes installation using OLM as experimental and states that GitLab does not support issues related to instances deployed using OLM.
- Chart discovery runs after the operator is ready and before dependencies are created.
- Current GitLab Operator CRDs accept `spec.chart.version` and free-form `spec.chart.values`. The role validates chart values separately from CRD admission.
- Chart 10 requires PostgreSQL, Redis, and object storage. Managed PostgreSQL and Redis are the default. Missing S3 settings stop the run before any dependency is created.
- Upstream GitLab chart 9.x supports bundled PostgreSQL, Redis, MinIO, and Prometheus, or external services. ADO supports only the external layout for new installs. It disables the bundled services and uses the same dependencies as chart 10, because the bundled MinIO images are no longer published on Docker Hub and early 9.x charts reference removed Bitnami images.
- New installs pass Secret `gitlab-root-password-secret` through `global.initialRootPassword`. Reruns keep the installed reference and Secret. A GitLab installed before this fix keeps the password the chart generated in `gitlab-gitlab-initial-root-password`.
- PostgreSQL ranges follow the [GitLab requirements](https://docs.gitlab.com/install/requirements/#postgresql): chart 9.x (GitLab 18) supports 16.5 through 17.x, and chart 10.x (GitLab 19) supports 17.x through 18.x. GitLab's [deprecation notes](https://docs.gitlab.com/update/deprecations/#support-for-postgresql-17) confirm PostgreSQL 18 for external databases from 19.0. New managed databases use `registry.redhat.io/rhel9/postgresql-16:9.9-1798090327` or `registry.redhat.io/rhel9/postgresql-18:9.9-1798088098`.
- A custom image whose name shows an incompatible version is refused. If the name shows no version, the role continues and you must confirm compatibility. The earlier default `postgresql-15:latest` is treated as unset. Every new managed database gets an image supported by the resolved chart.
- For a new external database, a temporary Pod reads the server version before dependencies are created. The server must already have database `gitlabhq_production` and user `gitlab`.
- Every rerun checks the version of an existing PostgreSQL before reconciliation. The role reads it from the managed image name. For an external database, or a managed image that names no version, a temporary Pod queries the server with the Secret the installed GitLab uses. An unsupported version or an unreachable server stops the run. Upgrade or replace the database outside ADO, then rerun.
- Existing PostgreSQL Deployments keep their image, PVCs, and credentials. The role changes only the tuning described below and never upgrades, migrates, or resets a database.
- The chart 9.x values were rendered with Helm against charts 9.0.0 and 9.11.4. They have not been verified on a live cluster. Charts older than 9 are refused for new installs.
- A chart 9.x GitLab installed by an earlier release keeps its bundled dependencies.
- Gitaly needs block storage or another filesystem with reliable POSIX file locking. By default the role refuses a StorageClass whose provisioner contains `nfs`. PostgreSQL and Redis may use a different class, including NFS. The role does not provision storage. An existing Gitaly PVC (`repo-data-gitlab-gitaly-0`) keeps its class.
- `gitlab_install_allow_unsupported_nfs: true` accepts an NFS StorageClass for Gitaly and records that choice in the job output. GitLab does [not support NFS for repository storage](https://docs.gitlab.com/administration/nfs/), and performance, file locking, and data integrity problems may occur. Use it only for non-critical testing. Gitaly keeps a persistent `ReadWriteOnce` volume. Every other check still applies, including the refusal to move an existing volume, and reruns need the same setting. For supported storage, use a block-backed StorageClass such as OpenShift Data Foundation Ceph RBD, LVM Storage, or your cloud provider's block storage. The override was validated by rendering charts 9.x and 10.x with Helm and has not been verified on a live cluster.
- Persistent GitLab data uses PVCs. The role fails if an existing Redis Deployment still uses `emptyDir`.
- Object storage must come from an existing S3-compatible service. A persistent volume StorageClass does not replace S3. This role never deploys, changes, or removes an object storage service.
- Before writing connection Secrets, a Job checks that the required buckets exist. It creates missing buckets only when `gitlab_install_object_storage_create_buckets` is `true`.
- Setting `gitlab_install_object_storage_tls_verify` to `false` keeps HTTPS and skips verification for the bucket check, the registry (`skipverify`), and backups (`check_ssl_certificate`). GitLab object storage in Rails and Workhorse has no supported skip option and still verifies, so the role reports that limitation. For a private or self-signed certificate, set `gitlab_install_object_storage_ca_cert`. The role stores it in ConfigMap `gitlab-s3-ca`, trusts it in the bucket check, and adds it to `global.certificates.customCAs`, which GitLab uses for its outbound connections. Reruns keep an installed CA and do not rewrite installed connection Secrets. These settings do not affect OpenShift API or Route TLS.
- An installed GitLab keeps its connection Secrets, credentials, buckets, and data. MinIO resources created by earlier releases (`gitlab-object-storage`, `gitlab-minio`) are left running and untouched. Every rerun validates the referenced Secrets and checks the installed connection from inside the cluster. An unavailable service stops the run and leaves the connection unchanged. Connections without an explicit endpoint and static keys are kept without that check.
- If an installed GitLab's connection Secret is missing, supply the S3 endpoint and keys it used. The role recreates only the missing Secrets and refuses an endpoint or bucket that differs from surviving settings. A missing registry or backup Secret is recreated from the installed connection. Existing Secrets are never overwritten.
- To correct an installation that never started, set `gitlab_install_object_storage_replacement` to `replace` with the new S3 settings. The role allows this only when the GitLab resource is `Preparing`, has no recorded `status.version`, uses the in-namespace database created with it, and its namespace holds no GitLab application workloads or repository volumes. After the new buckets pass validation, the role writes new Secrets with a suffix and points GitLab at them. Previous Secrets, buckets, and data stay in place. Any other state, including one the role cannot inspect, requires an administrator-managed migration. With `review`, or without authorization, the run stops before changing storage. Reruns after a replacement keep the new connection. A fresh install ignores this setting.
- If GitLab pods are on NotReady or unreachable nodes, the role stops and names the pods and nodes. It never repairs nodes or force-deletes pods. The check is skipped when the credentials cannot list nodes.
- GitLab is served through OpenShift Routes, which OpenShift creates from Ingress objects. Chart 10 defaults to Gateway API with Envoy, so the role sets `global.gatewayApi.enabled`, `installEnvoy`, and `configureCertmanager` to `false` and `global.ingress.enabled` to `true`. Chart 9.x already defaults to Ingress. The role installs no ingress controller, Gateway API operator, or CRDs. These values were rendered with Helm for charts 9.0.0, 9.11.4, 10.0.0, and 10.7.0 in every TLS mode and have not been verified on a live cluster.
- The chart enables GitLab Agent Server (KAS) by default. The role sets its host to `kas.<domain>`, using the same domain as `registry.<domain>`, and agents connect over `wss://`. Its Ingress uses the same TLS settings as the other GitLab Ingresses. The role verifies only the main GitLab Route, and a cert-manager certificate covers only the GitLab hostname.
- TLS mode `edge` uses the OpenShift ingress certificate. Other modes create or reuse a Secret and then configure the Route. A Secret alone does not configure the Route.
- Disconnected installs must supply mirrored operator, chart, and workload images. Configurable image variables do not by themselves make the install disconnected-ready.
- Existing chart versions, PVCs, Secrets, and endpoints are preserved. Requested changes that need a data migration fail with a clear message.
- Using AAP and Without AAP run this same role from `ado-deploy-and-configure-bootstrap.yml`.

### Managed PostgreSQL tuning

The role applies GitLab's [required PostgreSQL settings](https://docs.gitlab.com/administration/postgresql/tune/). Before GitLab 19.4 these were listed under [installation requirements](https://docs.gitlab.com/install/requirements/#postgresql-settings).

| Setting | ADO value | GitLab requirement |
|---------|-----------|--------------------|
| `max_connections` | `400`, or more for larger replica counts | At least 400 from GitLab 18.4 |
| `max_locks_per_transaction` | `256`, raised so that this value times `max_connections` is at least 100000 | Not documented. Sized by ADO for schema initialization |
| `shared_buffers` | 25% of container memory, at least `2GB` | At least 2GB |
| `work_mem` | `8MB` | At least 8MB |
| `maintenance_work_mem` | `64MB` | At least 64MB |
| `statement_timeout` | `60000` ms | At most 60000 ms, and 15000 to 60000 ms from GitLab 18.6 |

- GitLab loads its schema in one transaction, which holds about 24000 to 28000 locks. The PostgreSQL default of 64 locks for each of 100 connections can fail with `out of shared memory`.
- The Red Hat PostgreSQL images have environment variables for only some of these settings. Their `/usr/bin/run-postgresql` script passes its arguments to `postgres`, so the role sets every value as a `-c name=value` container argument.
- Sizing uses the memory limit, or the request when there is no limit. `shared_buffers` never exceeds half of that memory or the request. Each connection is budgeted about 5MiB of the remaining memory. Below 4Gi the role reduces these values and reports which GitLab minimums are not met. Below 1Gi it stops before changing PostgreSQL.
- On a rerun, an ADO-managed Deployment with different settings is updated and restarts once. The Deployment uses the `Recreate` strategy so that only one server opens the data directory. Matching settings cause no update and no restart. The role refuses to restart PostgreSQL while a migration is running without failures.
- After PostgreSQL starts, temporary Pod `gitlab-postgres-check` runs `SHOW` for each setting through the same Service and credentials GitLab uses. A mismatch fails the run.
- External databases, earlier StatefulSets, Deployments ADO did not create, Deployments with a changed startup command, and images not named `postgresql-16`, `postgresql-17`, or `postgresql-18` are not tuned. Configure those yourself.

To inspect the settings yourself:

```bash
oc exec deployment/gitlab-postgresql -n gitlab-system -c postgres -- \
  psql -c 'SHOW max_connections' -c 'SHOW max_locks_per_transaction' -c 'SHOW shared_buffers'
```

### Migrations and readiness

- The role waits up to 90 minutes. It reports success only when the GitLab resource is `Running`, the migration Job succeeded, and the webservice, sidekiq, and gitaly workloads are ready. `gitlab-shell`, `toolbox`, and `registry` must also be ready when present.
- An active migration is left running. If the wait ends first, the message says so. Rerun to keep waiting.
- The migration Job retries failed attempts inside the same pod. After `gitlab_install_migration_max_failures` failed attempts, or when the Job fails, the role stops and reports the error lines from the migration log, a likely fix, and commands to inspect the Job.
- The role never deletes migration Jobs. The GitLab Operator does not retry a failed Job. Correct the cause, delete only that Job, and rerun:

```bash
oc get jobs -n gitlab-system -l app=migrations
oc logs -n gitlab-system -l app=migrations -c migrations --previous --tail=100
oc delete job <migration-job> -n gitlab-system
```

- Kubernetes removes the pod when a Job fails. The role keeps the error it read while waiting. If the pod was already gone when the run started, look for database errors in the PostgreSQL log:

```bash
oc exec deployment/gitlab-postgresql -n gitlab-system -c postgres -- \
  sh -c "grep -h -A1 ERROR /var/lib/pgsql/data/userdata/log/* | tail -20"
```

Tuning and readiness were validated with unit tests, a simulated Kubernetes API, and local PostgreSQL 16 and 18 servers from the upstream `sclorg` images. They have not been verified on a live cluster.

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
│   ├── check-gitlab-nodes.yml
│   ├── configure-gitlab-object-storage.yml
│   ├── configure-gitlab-tls.yml
│   ├── delete-gitlab-operator.yml
│   ├── ensure-gitlab-buckets.yml
│   ├── install-gitlab-external-deps.yml
│   ├── install-gitlab-olm-operator.yml
│   ├── install-gitlab-operator.yml
│   ├── main.yml
│   ├── provision-gitlab-postgres.yml
│   ├── provision-gitlab-redis.yml
│   ├── report-gitlab-operator.yml
│   ├── resolve-gitlab-chart-version.yml
│   ├── resolve-gitlab-install-contract.yml
│   ├── resolve-gitlab-object-storage.yml
│   ├── resolve-gitlab-olm-operator.yml
│   ├── tune-gitlab-postgres.yml
│   ├── verify-gitlab-postgres.yml
│   └── wait-gitlab-ready.yml
└── vars/
    └── main.yml
```
