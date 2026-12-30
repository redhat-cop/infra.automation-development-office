#!/usr/bin/python
# -*- coding: utf-8 -*-

# Copyright: Contributors to the infra.automation_development_office collection
# GNU General Public License v3.0+
# (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

"""Report and wait for GitLab migration and workload readiness."""

from __future__ import absolute_import, division, print_function


__metaclass__ = type


DOCUMENTATION = r"""
---
module: gitlab_readiness_info
version_added: 2.2.0
short_description: Wait for GitLab migrations and workloads to become ready
description:
  - Reads the GitLab custom resource named C(gitlab) and the Jobs, pods,
    Deployments, and StatefulSets in its namespace.
  - Waits until GitLab is ready, the migration Job fails, or O(retries) run out.
  - Tells an active migration apart from a failed one and returns the error
    lines from the migration log.
  - Sends only read requests. It never changes or deletes cluster resources.
options:
  host:
    description:
      - URL of the Kubernetes API server.
    type: str
    required: true
  api_key:
    description:
      - Bearer token for the Kubernetes API.
    type: str
    required: true
  validate_certs:
    description:
      - Whether to verify the API server certificate.
    type: bool
    default: true
  namespace:
    description:
      - Namespace of the GitLab installation.
    type: str
    required: true
  retries:
    description:
      - Number of additional checks after the first one.
    type: int
    default: 0
  delay:
    description:
      - Seconds between checks.
    type: int
    default: 15
  max_failures:
    description:
      - Treat a retrying migration Job as failed after this many failed attempts.
      - V(0) waits until the Job itself ends.
    type: int
    default: 3
author:
  - Automation Development Office (@Automation-Development-Office)
"""

EXAMPLES = r"""
- name: Wait for GitLab
  infra.automation_development_office.gitlab_readiness_info:
    host: https://api.example.com:6443
    api_key: "{{ token }}"
    namespace: gitlab-system
    retries: 360
    delay: 15
  register: gitlab_readiness
"""

RETURN = r"""
state:
  description: V(ready), V(waiting), or V(failed).
  returned: always
  type: str
phase:
  description: Phase reported by the GitLab custom resource.
  returned: always
  type: str
migration:
  description: State, Job name, failed attempts, and pod of the migration Job.
  returned: always
  type: dict
pending:
  description: Required workloads that are missing or not ready.
  returned: always
  type: list
  elements: str
summary:
  description: One-line description of the installation status.
  returned: always
  type: str
report:
  description: Migration errors and recovery steps. Empty when there is nothing to report.
  returned: always
  type: str
"""

import http.client

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.urls import open_url
from ansible_collections.infra.automation_development_office.plugins.module_utils import gitlab_readiness


def main():
    module = AnsibleModule(
        argument_spec={
            "host": {"type": "str", "required": True},
            "api_key": {"type": "str", "required": True, "no_log": True},
            "validate_certs": {"type": "bool", "default": True},
            "namespace": {"type": "str", "required": True},
            "retries": {"type": "int", "default": 0},
            "delay": {"type": "int", "default": 15},
            "max_failures": {"type": "int", "default": 3},
        },
        supports_check_mode=True,
    )
    params = module.params
    host = params["host"].rstrip("/")
    headers = {"Authorization": "Bearer " + params["api_key"]}

    def get(path):
        try:
            with open_url(host + path, method="GET", headers=headers, timeout=30,
                          validate_certs=params["validate_certs"]) as response:
                return response.read().decode("utf-8", "replace")
        except (OSError, ValueError, http.client.HTTPException):
            return None

    result = gitlab_readiness.wait(get, params["namespace"], params["retries"], params["delay"], params["max_failures"])
    module.exit_json(changed=False, **result)


if __name__ == "__main__":
    main()
