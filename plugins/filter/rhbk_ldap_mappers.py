# Copyright: Contributors to the Automation Development Office project
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Jinja filters for Keycloak LDAP default mapper preservation and sync checks."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from ansible.errors import AnsibleFilterError


DOCUMENTATION = r"""
  name: rhbk_ldap_mappers
  short_description: Keycloak LDAP default mapper and sync helpers
  version_added: "2.1.4"
  description:
    - Builds Keycloak 26.2 default LDAP user mappers from vendor, attributes,
      and edit mode. Parses LDAP user-sync results including failed counts.
  options: {}
"""

EXAMPLES = r"""
defaults: "{{ ldap_config | infra.automation_development_office.rhbk_keycloak_default_ldap_user_mappers }}"
"""

RETURN = r"""
  _value:
    description: Mapper list or sync/readiness mapping
    type: raw
"""


def _helper():
    helper = (
        Path(__file__).resolve().parents[2]
        / "roles/bootstrap_generate_env_vars/files/rhbk_ldap_federation.py"
    )
    spec = importlib.util.spec_from_file_location("rhbk_ldap_federation", helper)
    if spec is None or spec.loader is None:
        raise AnsibleFilterError(f"Cannot load LDAP federation helper: {helper}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rhbk_keycloak_default_ldap_user_mappers(ldap_config: Any) -> list[dict[str, Any]]:
    cfg = ldap_config if isinstance(ldap_config, dict) else {}
    return _helper().keycloak_default_ldap_user_mappers(cfg)


def rhbk_merge_ldap_user_mappers(required: Any, extra: Any = None) -> list[dict[str, Any]]:
    required_list = required if isinstance(required, list) else []
    extra_list = extra if isinstance(extra, list) else []
    return _helper().merge_ldap_user_mappers(required_list, extra_list)


def rhbk_missing_ldap_user_mappers(existing: Any, desired: Any) -> list[dict[str, Any]]:
    existing_list = existing if isinstance(existing, list) else []
    desired_list = desired if isinstance(desired, list) else []
    return _helper().missing_ldap_user_mappers(existing_list, desired_list)


def rhbk_ldap_mapper_readiness(existing: Any, ldap_config: Any = None) -> dict[str, Any]:
    existing_list = existing if isinstance(existing, list) else []
    cfg = ldap_config if isinstance(ldap_config, dict) else {}
    return _helper().ldap_mapper_readiness(existing_list, cfg)


def rhbk_parse_ldap_sync_result(register: Any) -> dict[str, Any]:
    payload = {}
    status = 0
    if isinstance(register, dict):
        status = register.get("status") or 0
        payload = register.get("json") if isinstance(register.get("json"), dict) else register
    return _helper().parse_ldap_sync_result(status, payload)


class FilterModule:
    def filters(self):
        return {
            "rhbk_keycloak_default_ldap_user_mappers": rhbk_keycloak_default_ldap_user_mappers,
            "rhbk_merge_ldap_user_mappers": rhbk_merge_ldap_user_mappers,
            "rhbk_missing_ldap_user_mappers": rhbk_missing_ldap_user_mappers,
            "rhbk_ldap_mapper_readiness": rhbk_ldap_mapper_readiness,
            "rhbk_parse_ldap_sync_result": rhbk_parse_ldap_sync_result,
        }
