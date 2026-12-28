# Copyright: Contributors to the Automation Development Office project
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Translate Preflight / ADO mapper rows into Keycloak protocol mapper objects.

community.general.keycloak_client accepts only native mapper keys:
config, consentRequired, consentText, id, name, protocol, protocolMapper.

Preflight application token mapper rows use claim, claim_type, claim_value,
client_id, full_path, mapper_type and user_attribute. Those fields must be
translated before the module or the Keycloak protocol-mappers API is called.
The target client ID belongs on the client operation, not inside the mapper.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleFilterError


DOCUMENTATION = r"""
  name: rhbk_protocol_mappers
  short_description: Translate ADO mapper rows into Keycloak protocol mappers
  version_added: "2.1.4"
  description:
    - Converts Preflight application token mapper fields into the native
      Keycloak protocol mapper schema used by community.general.keycloak_client.
  options: {}
"""

EXAMPLES = r"""
native: "{{ rhbk_application_token_mappers | infra.automation_development_office.rhbk_native_protocol_mappers }}"
"""

RETURN = r"""
  _value:
    description: Native Keycloak protocol mapper list
    type: list
"""

SUPPORTED_MAPPER_TYPES = (
    "oidc-group-membership-mapper",
    "oidc-usermodel-property-mapper",
    "oidc-usermodel-attribute-mapper",
    "oidc-hardcoded-claim-mapper",
)
CLAIM_TYPES = ("String", "long", "int", "boolean", "JSON")
PREFLIGHT_MAPPER_KEYS = (
    "claim",
    "claim_type",
    "claim_value",
    "client_id",
    "full_path",
    "mapper_type",
    "user_attribute",
)
NATIVE_MAPPER_KEYS = (
    "config",
    "consentRequired",
    "consentText",
    "id",
    "name",
    "protocol",
    "protocolMapper",
)


def _text(value: Any) -> str:
    return str(value if value is not None else "").strip()


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return _text(value).lower() in ("1", "true", "yes", "on")


def _claim_type(value: Any) -> str:
    raw = _text(value) or "String"
    for allowed in CLAIM_TYPES:
        if raw.lower() == allowed.lower():
            return allowed
    raise AnsibleFilterError(
        "Unsupported token claim type '%s'. Use String, long, int, boolean or JSON."
        % raw
    )


def _token_flag(config: dict[str, Any], key: str) -> str:
    if key in config:
        return "true" if _bool(config.get(key)) else "false"
    return "true"


def _is_native_mapper(mapper: dict[str, Any]) -> bool:
    if not _text(mapper.get("protocolMapper")):
        return False
    if not isinstance(mapper.get("config"), dict):
        return False
    return not any(key in mapper for key in PREFLIGHT_MAPPER_KEYS)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AnsibleFilterError(message)


def translate_protocol_mapper(mapper: Any, index: int = 0) -> dict[str, Any]:
    """Return one native Keycloak protocol mapper. Raise on unsupported input."""
    label = "mapper %s" % (index + 1)
    _require(isinstance(mapper, dict), "%s must be a mapping." % label)

    name = _text(mapper.get("name"))
    _require(bool(name), "%s needs a mapper name." % label)

    if _is_native_mapper(mapper):
        native = {key: mapper[key] for key in NATIVE_MAPPER_KEYS if key in mapper}
        native["name"] = name
        native["protocol"] = _text(mapper.get("protocol")) or "openid-connect"
        native["protocolMapper"] = _text(mapper.get("protocolMapper"))
        native["config"] = dict(mapper.get("config") or {})
        _require(
            bool(native["protocolMapper"]),
            "%s '%s' needs protocolMapper." % (label, name),
        )
        return native

    mapper_type = _text(mapper.get("protocolMapper") or mapper.get("mapper_type"))
    _require(bool(mapper_type), "%s '%s' needs a mapper type." % (label, name))
    _require(
        mapper_type in SUPPORTED_MAPPER_TYPES,
        "%s '%s' uses unsupported mapper type '%s'. Supported types: %s."
        % (label, name, mapper_type, ", ".join(SUPPORTED_MAPPER_TYPES)),
    )

    existing_config = mapper.get("config") if isinstance(mapper.get("config"), dict) else {}
    claim = _text(
        mapper.get("claim")
        or existing_config.get("claim.name")
        or name
    )
    _require(bool(claim), "%s '%s' needs a token claim name." % (label, name))
    claim_type = _claim_type(mapper.get("claim_type") or existing_config.get("jsonType.label"))

    config = {
        "claim.name": claim,
        "jsonType.label": claim_type,
        "access.token.claim": _token_flag(existing_config, "access.token.claim"),
        "id.token.claim": _token_flag(existing_config, "id.token.claim"),
        "userinfo.token.claim": _token_flag(existing_config, "userinfo.token.claim"),
    }

    if mapper_type == "oidc-group-membership-mapper":
        full_path = mapper.get("full_path")
        if full_path is None:
            full_path = existing_config.get("full.path", False)
        config["full.path"] = "true" if _bool(full_path) else "false"
    elif mapper_type in (
        "oidc-usermodel-property-mapper",
        "oidc-usermodel-attribute-mapper",
    ):
        user_attribute = _text(
            mapper.get("user_attribute") or existing_config.get("user.attribute")
        )
        _require(
            bool(user_attribute),
            "%s '%s' needs a user attribute or property name." % (label, name),
        )
        config["user.attribute"] = user_attribute
    elif mapper_type == "oidc-hardcoded-claim-mapper":
        claim_value = mapper.get("claim_value")
        if claim_value is None:
            claim_value = existing_config.get("claim.value")
        _require(
            claim_value is not None and _text(claim_value) != "",
            "%s '%s' needs a hardcoded claim value." % (label, name),
        )
        config["claim.value"] = _text(claim_value)

    return {
        "name": name,
        "protocol": _text(mapper.get("protocol")) or "openid-connect",
        "protocolMapper": mapper_type,
        "config": config,
    }


def rhbk_native_protocol_mappers(mappers: Any) -> list[dict[str, Any]]:
    """Translate a mapper list. Empty or omitted input becomes an empty list."""
    if mappers in (None, "", []):
        return []
    if not isinstance(mappers, list):
        raise AnsibleFilterError("Protocol mappers must be a list.")
    return [translate_protocol_mapper(mapper, index) for index, mapper in enumerate(mappers)]


class FilterModule:
    def filters(self):
        return {
            "rhbk_native_protocol_mappers": rhbk_native_protocol_mappers,
        }
