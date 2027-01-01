# Role: `ocp_console_plugins`

Enable or disable registered OpenShift `ConsolePlugin` resources on `consoles.operator.openshift.io/cluster`. Unlisted plug-ins stay enabled or disabled as they already are. This role does not install operators and does not deploy a console.

## Role Author

Automation Development Office

## ✅ Role Requirements

- OpenShift/Kubernetes API access with permission to list `ConsolePlugin` resources and patch `Console` `cluster`.
- `kubernetes.core` collection installed.
- Each name in `ocp_console_plugins_enable` must already exist as a `ConsolePlugin`. Install the operator that provides the plug-in first.

## 📦 Role Variables

| Variable | Description | Required | Default |
| -------- | ----------- | -------- | ------- |
| `ocp_console_plugins_enable` | ConsolePlugin names to add to `spec.plugins`. | No | `[]` |
| `ocp_console_plugins_disable` | ConsolePlugin names to remove from `spec.plugins`. | No | `[]` |

A name cannot appear in both lists. An empty pair of lists is a successful no-op: the role reads the cluster and leaves `spec.plugins` unchanged.

## 🚀 Role Usage

```yaml
- name: ADO | Configure OpenShift console plug-ins
  hosts: localhost
  gather_facts: false
  vars:
    ocp_console_plugins_enable:
      - kubevirt-plugin
    ocp_console_plugins_disable: []
  roles:
    - role: infra.automation_development_office.ocp_console_plugins
```

## 🧪 Role Molecule Testing

No Molecule scenario. Unit tests live in `tests/unit/roles/test_ocp_console_plugins.py`. Run generated mapping tests with `tests/unit/bootstrap/test_console_plugins_generated.py`.

## 📁 Role Structure

```text
roles/ocp_console_plugins/
├── README.md
├── defaults/main.yml
├── meta/main.yml
└── tasks/main.yml
```
