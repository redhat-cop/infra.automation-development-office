# Role: infra.automation_development_office.grafana_upload_dashboards

Render Grafana dashboards and import them through the Grafana HTTP API.
Before upload, the role ensures each required destination folder exists:
it reuses a folder with the same title, creates the folder when missing,
and imports the dashboard with that folder's actual UID. Configure Folders
does not need to run first. The role waits for Grafana `/api/health`
before listing datasources, ensuring folders, or uploading dashboards.
A health timeout still fails the play.
Before waiting, the role resolves `grafana_hostname`, falling back to
`grafana_install_hostname` when the primary hostname is missing or empty.
It stores the resolved value separately and passes it to the health check.
This uses the same saved configuration for Preflight Without AAP and
Preflight Using AAP, including on Ansible Core 2.16.

## Role Author

- Automation Development Office

## ✅ Role Requirements

- Ansible Core
- Grafana HTTP API reachable at `https://{{ grafana_hostname }}`
- Grafana admin credentials or `grafana_api_key`
- Dashboard JSON or `.json.j2` files from `grafana_folders` or the legacy
  `grafana_dashboards` list

## 📦 Role Variables

| Variable | Description | Required | Default |
| --- | --- | --- | --- |
| `grafana_hostname` | Grafana hostname without scheme. | ✅ | — |
| `grafana_admin_user` | Grafana admin username. | ❌ | `admin` |
| `grafana_admin_password` | Grafana admin password when `grafana_api_key` is empty. | ❌ | `""` |
| `grafana_api_key` | Optional Grafana API bearer token. | ❌ | `""` |
| `grafana_folders` | Folder rows with `name`, `source_type`, `source`, and `dashboards_path`. | ❌ | `[]` |
| `grafana_dashboards` | Legacy dashboard list used when `grafana_folders` is empty. | ❌ | `[]` |
| `grafana_include_builtin_dashboards` | Keep built-in folder rows when `true`. | ❌ | `true` |
| `grafana_group_cluster_dashboards` | Keep the shared `Openshift` folder row when present. | ❌ | `true` |
| `grafana_validate_certs` | Validate TLS on Grafana API calls. | ❌ | `false` |

## 🚀 Role Usage

```yaml
- name: Upload Grafana dashboards
  hosts: localhost
  gather_facts: false
  roles:
    - role: infra.automation_development_office.grafana_upload_dashboards
      vars:
        grafana_hostname: grafana.apps.example.com
        grafana_admin_user: admin
        grafana_admin_password: "{{ vault_grafana_admin_password }}"
```

Configure Dashboards can run without a prior Configure Folders job.
The upload role creates a missing destination folder such as
`Applications` and then imports dashboards into that folder.

## 🧪 Role Molecule Testing

No Molecule scenario ships with this role yet. Validate with the
Configure Dashboards playbook or the Grafana orchestrator.

```bash
ansible-playbook playbooks/grafana/ado-deploy-dashboards-bootstrap.yml \
  -e env=dev
```

## 📁 Role Structure

```text
grafana_upload_dashboards/
├── defaults/
│   └── main.yml
├── files/
│   └── adapt-dashboard-for-folder.py
├── handlers/
│   └── main.yml
├── meta/
│   └── main.yml
├── README.md
├── tasks/
│   ├── main.yml
│   ├── grafana-upload-dashboards.yml
│   ├── collect-folder-dashboards.yml
│   ├── ensure-dashboard-folders.yml
│   ├── ensure-one-dashboard-folder.yml
│   ├── materialize-dashboard.yml
│   └── upload-dashboard.yml
└── vars/
    └── main.yml
```
