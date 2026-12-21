# Role: infra.automation_development_office.rhbk_client

Rhbk Client automation role. Primary tasks include: Create RHBK Client; Delete RHBK client; Assert required inputs are set; Show the effective Keycloak target.

When Keycloak client create/update fails, the role keeps ``no_log`` on the API call and fails with a non-secret failure category (`module-args`, `tls`, `auth`, `not-found`, `unreachable`, or `api`) plus the target URL/realm/client id. Module argument validation failures, including unsupported ``protocol_mappers`` keys, are classified as ``module-args`` rather than a generic Keycloak connectivity or API failure. Credentials and API bodies are not printed.

Protocol mapper input may use Preflight application token mapper fields (``claim``, ``claim_type``, ``claim_value``, ``client_id``, ``full_path``, ``mapper_type``, ``user_attribute``) or native Keycloak mapper objects. The role translates those rows with ``rhbk_native_protocol_mappers`` before calling ``community.general.keycloak_client`` or the Keycloak protocol-mappers API. The target client ID stays on the client operation. Unsupported mapper types are rejected before Keycloak is contacted. Day 2 Application Token Mappers sets ``rhbk_client_mappers_only`` so the existing client is not recreated.

## Role Author

Automation Development Office

## ✅ Role Requirements

- Ansible Core
- Required collections listed in `collections/requirements.yml`
- Inventory or extra variables appropriate for the target platform

## 📦 Role Variables

| Variable | Description |
|----------|-------------|
| `rhbk_hostname` | Keycloak route host used to create or update the client. |
| `rhbk_realm` | Existing realm that already contains, or will contain, the client. Required even when Realm creation is not selected. Overlay does not invent `Dev` or `rhlab`. |
| `rhbk_client` | Client ID to create or update. |
| `rhbk_admin_user` | Keycloak admin user. |
| `rhbk_admin_password` | Keycloak admin password. |
| `rhbk_client_state` | Desired state used by role tasks when supported. |
| `rhbk_default_client_scopes` | Client scope names to attach as defaults after create (e.g. `groups`). |
| `rhbk_attach_default_client_scopes` | When true, attach `rhbk_default_client_scopes` after client create. |
| `rhbk_protocol_mappers` | Optional OIDC protocol mapper list applied to the target client. Accepts Preflight mapper fields or native Keycloak mapper objects. Translated before API mutation. |
| `rhbk_client_mappers_only` | When true, skip client create/update and only apply protocol mappers to an existing client. |

## 🚀 Role Usage

### Bootstrap Usage

#### ado-manage-client-bootstrap.yml

```yaml
- name: ADO | Manage RHBK client
  hosts: localhost
  gather_facts: false
  vars:
    component: rhbk
  vars_files:
    - group_vars/all/{{ env }}/infra_config_vars.yml
    - group_vars/all/{{ env }}/vault_{{ component }}.yml
    - group_vars/all/{{ env }}/vars_{{ component }}.yml
  no_log: false
  environment:
    K8S_AUTH_HOST: '{{ host }}'
    K8S_AUTH_API_KEY: '{{ token }}'
    K8S_AUTH_VERIFY_SSL: '{{ (verify_ssl | bool) | ternary(''yes'',''no'') }}'
  pre_tasks:
    - name: ADO | Resolve vars for component from framework defaults + env overrides
      ansible.builtin.include_role:
        name: infra.automation_development_office.bootstrap_resolve_component
  roles:
    - role: infra.automation_development_office.rhbk_client
```

#### ado-manage-entraid-idp.yml

```yaml
- name: ADO | Manage RHBK Entra ID identity provider
  hosts: localhost
  vars:
    component: rhbk
  vars_files:
    - group_vars/all/{{ env }}/infra_config_vars.yml
    - group_vars/all/{{ env }}/vault_{{ component }}.yml
    - group_vars/all/{{ env }}/vars_{{ component }}.yml
  roles:
    - role: infra.automation_development_office.rhbk_client
```

## 🧪 Role Molecule Testing

Run Molecule scenarios from the role directory when a scenario is available.

This role runs tasks such as:

- Create RHBK Client
- Delete RHBK client
- Assert required inputs are set
- Build Keycloak base URL
- Show the effective Keycloak target

```bash
cd roles/rhbk_client
molecule test
```

## 📁 Role Structure

```text
roles/rhbk_client/
  README.md
  defaults/
  handlers/
  meta/
  tasks/
  tests/
  vars/
```
