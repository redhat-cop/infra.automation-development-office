# Technical debt: AAP 2.7 Contoller token endpoint 404

Status: open (recorded 2026-03-14)  
Scope: do **not** convert these paths in the Hub EE / URI auth pass.

## Problem

On AAP 2.7, `/api/controller/v2/tokens/` is absent. Modules and roles from
`ansible.controller` / `infra.aap_configuration` that mint a Contoller token from
username/password can fail with HTTP 404 even when administrator Basic auth and
OAuth Bearer auth work against the Contoller API.

## Already converted (this pass)

- Hub EE Container Registry credential (`ensure_controller_credential_uri.yml`)
- Hub EE execution environment (`ensure_controller_ee_uri.yml`)
- Organization create (`ensure_controller_organization.yml` URI create)
- Galaxy/Hub API Token credential ensure + org attach (URI helpers)
- Optional Contoller user ensure on Galaxy hub-only path (URI)

OAuth Bearer remains supported when a token is provided.

## Remaining paths that may still hit token mint 404

Do not expand this list into a redesign here. Convert only when a live
admin-only failure is confirmed for that path.

| Area | Location | Module / role |
|------|----------|---------------|
| Labels | `bootstrap_controller/tasks/apply_aap_25_plus.yml` | `ansible.controller.label` |
| Inventory source | `bootstrap_controller/tasks/apply_aap_25_plus.yml` | `ansible.controller.inventory_source` |
| Inventory ensure | `bootstrap_controller/tasks/ensure_controller_inventory.yml` | `ansible.controller.inventory` |
| Project sync | `bootstrap_controller/tasks/sync_projects.yml` | `ansible.controller.project_update` |
| Project sync | `bootstrap_controller/tasks/sync_one_controller_project.yml` | `ansible.controller.job_wait`, `ansible.controller.project_update` |
| Project ensure | `bootstrap_controller/tasks/sync_controller_projects_before_templates.yml` | `ansible.controller.project` |
| Dispatch roles | `bootstrap_controller/tasks/job_templates.yml` | `ansible.controller.controller_job_templates` |
| Dispatch roles | `bootstrap_controller/tasks/projects.yml` | `ansible.controller.controller_projects` |
| Dispatch roles | `bootstrap_controller/tasks/orgs.yml` | `ansible.controller.controller_organizations` |
| Dispatch roles | `bootstrap_controller/tasks/inventories.yml` | `ansible.controller.controller_inventories` |
| Dispatch roles | `bootstrap_controller/tasks/hosts.yml` | `ansible.controller.controller_hosts` |
| Dispatch roles | `bootstrap_controller/tasks/execution_environments.yml` | `ansible.controller.controller_execution_environments` |
| Dispatch roles | `bootstrap_controller/tasks/credentials.yml` | `ansible.controller.controller_credentials` |
| Credential apply | `bootstrap_controller/tasks/ensure_controller_credential.yml` → `apply_one_controller_credential.yml` | `infra.aap_configuration` / controller credential role |
| EE apply (non-Hub) | `apply_aap_25_plus.yml` controller_execution_environments role | `infra.aap_configuration.controller_execution_environments` |
| License | `install_aap/tasks/activate_license.yml` | `ansible.controller.*` (verify if used) |

## Mitigation today

- Prefer OAuth token when available (existing path).
- Hub EE + Galaxy hub-only Contoller object ensure uses URI Basic/Bearer helpers.
- Full Contoller apply under admin-only AAP 2.7 may still need targeted URI
  conversions for the rows above when those steps fail in live testing.

## Out of scope

- Automatic token creation / Gateway token bridging
- Pulp or Gateway setting changes
- Preflight UI token UX (separate workstream)
