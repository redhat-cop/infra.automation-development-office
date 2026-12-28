# SPDX-License-Identifier: GPL-3.0-or-later
"""Build Keycloak LDAP federation ``ldap_config`` / group mapper defaults.

FreeIPA (IdM) runs on 389 Directory Server. Keycloak's vendor label is often
``rhds``, but FreeIPA-specific attributes (``ipaUniqueID``, subtree search,
posix object classes) must still be applied. Never invent bind credentials,
Base DN, or server URLs - only fill attribute defaults when the operator
selected federation and left those fields unset.

Default LDAP user mappers follow Keycloak 26.2
``LDAPStorageProviderFactory.onCreate``. Username mapping is required for
import: without the ``username`` mapper, Keycloak reports
``User returned from LDAP has null username``.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, MutableMapping, Optional


def _s(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _first(*values: Any) -> str:
    for value in values:
        text = _s(value)
        if text:
            return text
    return ""


def is_freeipa_provider(provider: Any, public: Optional[Mapping[str, Any]] = None) -> bool:
    """True when the form/options indicate FreeIPA / IdM LDAP."""
    pub = public or {}
    token = _s(provider).lower()
    if token in {"freeipa", "idm", "ipa", "rhds", "ldap"}:
        # Explicit FreeIPA / IdM markers win; plain ``ldap`` alone is not enough.
        if token in {"freeipa", "idm", "ipa"}:
            return True
    for key in ("federation_directory", "federation_vendor", "ldap_vendor"):
        if _s(pub.get(key)).lower() in {"freeipa", "idm", "ipa"}:
            return True
    # Lab convention: usersDn under cn=accounts implies FreeIPA tree.
    users_dn = _first(pub.get("federation_users_dn"), pub.get("usersDn")).lower()
    if "cn=accounts" in users_dn:
        return True
    return token in {"freeipa", "idm", "ipa"}


def freeipa_ldap_attribute_defaults() -> dict[str, str]:
    """Keycloak LDAP attribute defaults appropriate for FreeIPA / IdM."""
    return {
        "vendor": "rhds",
        "authType": "simple",
        "editMode": "READ_ONLY",
        "importEnabled": "true",
        "syncRegistrations": "false",
        "usernameLDAPAttribute": "uid",
        "rdnLDAPAttribute": "uid",
        # FreeIPA unique id (not RHDS nsuniqueid).
        "uuidLDAPAttribute": "ipaUniqueID",
        "userObjectClasses": "inetOrgPerson, posixAccount",
        # SUBTREE - FreeIPA accounts are not always one level under usersDn.
        "searchScope": "2",
        "connectionPooling": "true",
        "pagination": "true",
        "startTls": "false",
        "useTruststoreSpi": "ldapsOnly",
        "batchSizeForSync": "1000",
        "fullSyncPeriod": "-1",
        "changedSyncPeriod": "-1",
        "enabled": "true",
    }


LDAP_GROUP_MAPPER_MODES = ("READ_ONLY", "LDAP_ONLY", "IMPORT")


def normalize_ldap_group_mapper_mode(value: Any) -> str:
    """Return a Keycloak group-ldap-mapper mode. Unknown values use READ_ONLY."""
    token = _s(value).upper().replace("-", "_")
    if token in {"READONLY"}:
        return "READ_ONLY"
    if token in {"LDAPONLY"}:
        return "LDAP_ONLY"
    if token in LDAP_GROUP_MAPPER_MODES:
        return token
    return "READ_ONLY"


def freeipa_ldap_group_mapper_defaults(users_dn: str = "") -> dict[str, str]:
    """group-ldap-mapper defaults for FreeIPA ``cn=groups,cn=accounts,...``."""
    groups_dn = ""
    users = _s(users_dn)
    if users.lower().startswith("cn=users,"):
        groups_dn = "cn=groups," + users[len("cn=users,") :]
    elif "cn=accounts" in users.lower():
        # Fallback: replace users -> groups in the RDN only.
        groups_dn = users.replace("cn=users", "cn=groups", 1)
    return {
        "groups.dn": groups_dn,
        "group.name.ldap.attribute": "cn",
        "group.object.classes": "groupOfNames",
        "preserve.group.inheritance": "false",
        "ignore.missing.groups": "false",
        "membership.ldap.attribute": "member",
        "membership.attribute.type": "DN",
        # Empty user attribute is correct for DN membership in Keycloak.
        "membership.user.ldap.attribute": "",
        "mode": "READ_ONLY",
        "user.roles.retrieve.strategy": "LOAD_GROUPS_BY_MEMBER_ATTRIBUTE",
    }


def build_ldap_group_mapper_config(
    *,
    public: Mapping[str, Any],
    existing: Optional[Mapping[str, Any]] = None,
    users_dn: str = "",
) -> dict[str, str]:
    """Build ldap_group_config from Preflight LDAP Group Mapping fields.

    Form values win. Empty form fields keep a previous non-empty value, then
    FreeIPA-oriented defaults. Groups DN can be derived from Users DN.
    """
    pub = dict(public or {})
    merged = {
        key: _s(value)
        for key, value in dict(existing or {}).items()
        if _s(value)
    }
    defaults = freeipa_ldap_group_mapper_defaults(
        _first(users_dn, pub.get("federation_users_dn"))
    )
    for key, value in defaults.items():
        if not _s(merged.get(key)):
            merged[key] = value

    field_map = (
        ("groups.dn", ("group_mapper_groups_dn", "groups.dn")),
        ("mode", ("group_mapper_sync_mode", "group_mapper_mode", "mode")),
        ("membership.ldap.attribute", ("group_mapper_membership_attribute",)),
        ("membership.attribute.type", ("group_mapper_membership_attribute_type",)),
        ("group.name.ldap.attribute", ("group_mapper_group_name_attribute",)),
        ("group.object.classes", ("group_mapper_group_object_classes",)),
        ("preserve.group.inheritance", ("group_mapper_preserve_inheritance",)),
        ("ignore.missing.groups", ("group_mapper_ignore_missing_groups",)),
    )
    for target, keys in field_map:
        incoming = _first(*(pub.get(key) for key in keys))
        if incoming:
            merged[target] = incoming

    merged["mode"] = normalize_ldap_group_mapper_mode(merged.get("mode"))
    if not _s(merged.get("groups.dn")):
        derived = freeipa_ldap_group_mapper_defaults(
            _first(users_dn, pub.get("federation_users_dn"))
        ).get("groups.dn", "")
        if derived:
            merged["groups.dn"] = derived
    return {key: _s(value) for key, value in merged.items() if _s(value) or key == "membership.user.ldap.attribute"}


def build_rhbk_ldap_config(
    *,
    public: Mapping[str, Any],
    secret: Mapping[str, Any],
    existing: Optional[Mapping[str, Any]] = None,
    apply_freeipa_defaults: bool = True,
) -> dict[str, Any]:
    """Merge form federation_* fields into a Keycloak ``ldap_config`` dict.

    Empty form strings never wipe a previously good value. Missing required
    connection fields stay absent so the role can fail with a clear assert
    instead of creating a blank Connection URL in Keycloak.
    """
    pub = dict(public or {})
    sec = dict(secret or {})
    # Drop blank existing values so they cannot block form/federation_* fills
    # (empty connectionUrl/bindDn in vault was the blank-Keycloak failure mode).
    merged: dict[str, Any] = {
        key: value for key, value in dict(existing or {}).items() if _s(value)
    }

    provider = _first(pub.get("federation_provider"), pub.get("federation_directory"), "ldap")
    use_freeipa = apply_freeipa_defaults and is_freeipa_provider(provider, pub)

    if use_freeipa:
        for key, value in freeipa_ldap_attribute_defaults().items():
            # Do not override an explicit existing non-empty value.
            if not _s(merged.get(key)):
                merged[key] = value
        # Correct common RHDS-only leftovers when the FreeIPA tree is in use
        # (vendor=rhds alone previously left nsuniqueid / one-level search).
        if _s(merged.get("uuidLDAPAttribute")).lower() == "nsuniqueid":
            merged["uuidLDAPAttribute"] = "ipaUniqueID"
        if _s(merged.get("searchScope")) == "1":
            merged["searchScope"] = "2"
        classes = _s(merged.get("userObjectClasses")).lower()
        if classes and "posixaccount" not in classes.replace(" ", ""):
            merged["userObjectClasses"] = "inetOrgPerson, posixAccount"
    else:
        merged.setdefault("vendor", "rhds")
        merged.setdefault("enabled", "true")
        merged.setdefault("authType", "simple")
        merged.setdefault("usernameLDAPAttribute", "uid")
        merged.setdefault("rdnLDAPAttribute", "uid")
        merged.setdefault("uuidLDAPAttribute", "nsuniqueid")
        merged.setdefault("userObjectClasses", "inetOrgPerson")
        merged.setdefault("searchScope", "1")

    field_map = (
        ("connectionUrl", ("federation_ldap_url", "connectionUrl", "connection_url")),
        ("bindDn", ("federation_bind_dn", "bindDn", "bind_dn")),
        ("usersDn", ("federation_users_dn", "usersDn", "users_dn")),
        ("bindCredential", ("federation_bind_password", "bindCredential", "bind_credential")),
    )
    sources: dict[str, Mapping[str, Any]] = {
        "federation_ldap_url": pub,
        "connectionUrl": pub,
        "connection_url": pub,
        "federation_bind_dn": pub,
        "bindDn": pub,
        "bind_dn": pub,
        "federation_users_dn": pub,
        "usersDn": pub,
        "users_dn": pub,
        "federation_bind_password": sec,
        "bindCredential": sec,
        "bind_credential": sec,
    }
    for target, keys in field_map:
        incoming = _first(*(sources[k].get(k) for k in keys if k in sources))
        if incoming:
            merged[target] = incoming
        # else: keep existing; never write ""

    # Vendor override from form when provided.
    vendor = _first(pub.get("federation_vendor"), pub.get("ldap_vendor"))
    if vendor:
        merged["vendor"] = vendor if vendor.lower() not in {"freeipa", "idm", "ipa"} else "rhds"

    merged.update(ldap_federation_tls_settings(pub, merged.get("connectionUrl")))
    return merged


def _truthy(value: Any) -> bool:
    if value is True:
        return True
    return _s(value).lower() in {"1", "true", "yes", "y", "on"}


def ldap_federation_tls_settings(
    public: Optional[Mapping[str, Any]] = None,
    connection_url: Any = "",
) -> dict[str, str]:
    """Map Federation Skip TLS / StartTLS onto Keycloak ldap_config.

    Plain ldap:// without StartTLS is not encrypted. LDAPS and StartTLS verify
    certificates unless Skip TLS is checked. Skip uses useTruststoreSpi=never.
    """
    pub = dict(public or {})
    url = _first(connection_url, pub.get("federation_ldap_url"), pub.get("connectionUrl"))
    lowered = url.lower()
    ldaps = lowered.startswith("ldaps://")
    start_tls = (not ldaps) and lowered.startswith("ldap://") and _truthy(
        pub.get("federation_start_tls")
    )
    skip = _truthy(pub.get("federation_skip_tls_verify"))
    if not ldaps and not start_tls:
        return {"startTls": "false", "useTruststoreSpi": "ldapsOnly"}
    return {
        "startTls": "true" if start_tls else "false",
        "useTruststoreSpi": "never" if skip else ("always" if start_tls else "ldapsOnly"),
    }


def merge_ldap_config_into_vault(
    vault_data: MutableMapping[str, Any],
    ldap_config: Mapping[str, Any],
) -> bool:
    """Write ``ldap_config`` into vault data. Returns True when changed."""
    existing = vault_data.get("ldap_config")
    if not isinstance(existing, dict):
        vault_data["ldap_config"] = {
            key: value for key, value in dict(ldap_config).items() if _s(value)
        }
        return True
    before = {key: value for key, value in existing.items() if _s(value)}
    updated = dict(before)
    for key, value in ldap_config.items():
        if _s(value):
            updated[key] = value
    # Remove keys that remain blank after merge.
    updated = {key: value for key, value in updated.items() if _s(value)}
    vault_data["ldap_config"] = updated
    return updated != before


def required_ldap_fields_missing(ldap_config: Mapping[str, Any]) -> list[str]:
    """Return required Keycloak LDAP keys that are blank."""
    missing = []
    for key in ("connectionUrl", "bindDn", "usersDn", "bindCredential"):
        if not _s(ldap_config.get(key)):
            missing.append(key)
    return missing


# Keycloak 26.2 LDAPStorageProviderFactory.onCreate mapper names / provider IDs.
KEYCLOAK_LDAP_MAPPER_BASELINE = "26.2"
LDAP_MAPPER_PROVIDER_TYPE = "org.keycloak.storage.ldap.mappers.LDAPStorageMapper"
USER_ATTRIBUTE_MAPPER = "user-attribute-ldap-mapper"
FULL_NAME_MAPPER = "full-name-ldap-mapper"
MSAD_ACCOUNT_MAPPER = "msad-user-account-control-mapper"
KERBEROS_PRINCIPAL_MAPPER = "kerberos-principal-attribute-mapper"
HARDCODED_ATTRIBUTE_MAPPER = "hardcoded-ldap-attribute-mapper"


def _cfg_value(ldap_config: Optional[Mapping[str, Any]], key: str, default: str = "") -> str:
    """Read a Keycloak ldap_config value that may be a string or a one-item list."""
    if not ldap_config:
        return default
    value = ldap_config.get(key, default)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else default
    text = _s(value)
    return text if text else default


def is_active_directory_vendor(ldap_config: Optional[Mapping[str, Any]] = None) -> bool:
    """True when Keycloak vendor is Active Directory (``ad``)."""
    return _cfg_value(ldap_config, "vendor").lower() == "ad"


def ldap_username_attribute(ldap_config: Optional[Mapping[str, Any]] = None) -> str:
    """Effective username LDAP attribute. Matches Keycloak LDAPConfig."""
    username = _cfg_value(ldap_config, "usernameLDAPAttribute")
    if username:
        return username
    return "cn" if is_active_directory_vendor(ldap_config) else "uid"


def ldap_rdn_attribute(ldap_config: Optional[Mapping[str, Any]] = None) -> str:
    """Effective RDN LDAP attribute. Matches Keycloak LDAPConfig."""
    rdn = _cfg_value(ldap_config, "rdnLDAPAttribute")
    if rdn:
        return rdn
    username = ldap_username_attribute(ldap_config)
    if username.lower() == "samaccountname":
        return "cn"
    return username


def ldap_edit_mode(ldap_config: Optional[Mapping[str, Any]] = None) -> str:
    """Return READ_ONLY, WRITABLE, or UNSYNCED. Keycloak defaults to READ_ONLY."""
    mode = _cfg_value(ldap_config, "editMode", "READ_ONLY").upper().replace("-", "_")
    if mode in {"READONLY"}:
        return "READ_ONLY"
    if mode in {"WRITABLE", "UNSYNCED", "READ_ONLY"}:
        return mode
    return "READ_ONLY"


def _user_attribute_mapper(
    name: str,
    user_model_attribute: str,
    ldap_attribute: str,
    *,
    read_only: str,
    always_read: str,
    mandatory: str,
) -> dict[str, Any]:
    return {
        "name": name,
        "providerId": USER_ATTRIBUTE_MAPPER,
        "providerType": LDAP_MAPPER_PROVIDER_TYPE,
        "config": {
            "user.model.attribute": user_model_attribute,
            "ldap.attribute": ldap_attribute,
            "read.only": read_only,
            "always.read.value.from.ldap": always_read,
            "is.mandatory.in.ldap": mandatory,
        },
    }


def keycloak_default_ldap_user_mappers(
    ldap_config: Optional[Mapping[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Return Keycloak 26.2 default LDAP mappers for the effective provider config.

    Derived from vendor, username/RDN attributes, and edit mode. FreeIPA uses
    the same ``uid`` username mapper as generic LDAP when those attributes
    are ``uid``. Active Directory follows Keycloak AD branches (``cn`` RDN,
    ``sAMAccountName`` or ``cn`` username, MSAD account controls).
    """
    cfg = dict(ldap_config or {})
    edit_mode = ldap_edit_mode(cfg)
    read_only = "true" if edit_mode in {"READ_ONLY", "UNSYNCED"} else "false"
    always_read = "true" if edit_mode in {"READ_ONLY", "WRITABLE"} else "false"
    username_attr = ldap_username_attribute(cfg)
    rdn_attr = ldap_rdn_attribute(cfg)
    active_directory = is_active_directory_vendor(cfg)
    mappers: list[dict[str, Any]] = [
        _user_attribute_mapper(
            "username",
            "username",
            username_attr,
            read_only=read_only,
            always_read="false",
            mandatory="true",
        )
    ]

    if rdn_attr.lower() == "cn":
        if username_attr.lower() == "cn":
            mappers.append(
                _user_attribute_mapper(
                    "first name",
                    "firstName",
                    "givenName",
                    read_only=read_only,
                    always_read=always_read,
                    mandatory="true",
                )
            )
        elif edit_mode == "WRITABLE":
            mappers.append(
                _user_attribute_mapper(
                    "first name",
                    "firstName",
                    "givenName",
                    read_only=read_only,
                    always_read=always_read,
                    mandatory="true",
                )
            )
            mappers.append(
                _user_attribute_mapper(
                    "username-cn",
                    "username",
                    "cn",
                    read_only=read_only,
                    always_read="false",
                    mandatory="true",
                )
            )
        else:
            mappers.append(
                {
                    "name": "full name",
                    "providerId": FULL_NAME_MAPPER,
                    "providerType": LDAP_MAPPER_PROVIDER_TYPE,
                    "config": {
                        "ldap.full.name.attribute": "cn",
                        "read.only": read_only,
                        "write.only": "false",
                    },
                }
            )
    else:
        mappers.append(
            _user_attribute_mapper(
                "first name",
                "firstName",
                "cn",
                read_only=read_only,
                always_read=always_read,
                mandatory="true",
            )
        )

    mappers.append(
        _user_attribute_mapper(
            "last name",
            "lastName",
            "sn",
            read_only=read_only,
            always_read=always_read,
            mandatory="true",
        )
    )
    mappers.append(
        _user_attribute_mapper(
            "email",
            "email",
            "mail",
            read_only=read_only,
            always_read="false",
            mandatory="false",
        )
    )
    create_attr = "whenCreated" if active_directory else "createTimestamp"
    modify_attr = "whenChanged" if active_directory else "modifyTimestamp"
    mappers.append(
        _user_attribute_mapper(
            "creation date",
            "createTimestamp",
            create_attr,
            read_only="true",
            always_read=always_read,
            mandatory="false",
        )
    )
    mappers.append(
        _user_attribute_mapper(
            "modify date",
            "modifyTimestamp",
            modify_attr,
            read_only="true",
            always_read=always_read,
            mandatory="false",
        )
    )
    if active_directory:
        mappers.append(
            {
                "name": "MSAD account controls",
                "providerId": MSAD_ACCOUNT_MAPPER,
                "providerType": LDAP_MAPPER_PROVIDER_TYPE,
                "config": {
                    "always.read.enabled.value.from.ldap": always_read,
                },
            }
        )

    # Keycloak onCreate sets a default Kerberos principal attribute, then
    # creates this mapper when the attribute is present.
    mappers.append(
        {
            "name": "Kerberos principal attribute mapper",
            "providerId": KERBEROS_PRINCIPAL_MAPPER,
            "providerType": LDAP_MAPPER_PROVIDER_TYPE,
            "config": {},
        }
    )

    sync_registrations = _truthy(_cfg_value(cfg, "syncRegistrations"))
    password_modify = _truthy(_cfg_value(cfg, "usePasswordModifyExtendedOp"))
    if (not active_directory) and sync_registrations and password_modify:
        mappers.append(
            {
                "name": "random initial password",
                "providerId": HARDCODED_ATTRIBUTE_MAPPER,
                "providerType": LDAP_MAPPER_PROVIDER_TYPE,
                "config": {
                    "ldap.attribute.name": "userpassword",
                    "ldap.attribute.value": "${RANDOM}",
                },
            }
        )
    return mappers


def required_ldap_user_mapper_names(
    ldap_config: Optional[Mapping[str, Any]] = None,
) -> list[str]:
    """Mapper names that must exist after federation configuration."""
    return [str(item["name"]) for item in keycloak_default_ldap_user_mappers(ldap_config)]


def _mapper_name(mapper: Any) -> str:
    if not isinstance(mapper, Mapping):
        return ""
    return _s(mapper.get("name"))


def merge_ldap_user_mappers(
    required: Optional[list[Mapping[str, Any]]] = None,
    extra: Optional[list[Mapping[str, Any]]] = None,
) -> list[dict[str, Any]]:
    """Merge required defaults with explicit ``ldap_user_mappers``.

    An empty extra list keeps required defaults. Extra entries with the same
    name replace the default definition used when that mapper is missing.
    Existing Keycloak mappers are not rewritten by this helper.
    """
    merged: list[dict[str, Any]] = []
    by_name: dict[str, int] = {}
    for mapper in list(required or []) + list(extra or []):
        name = _mapper_name(mapper)
        if not name:
            continue
        item = dict(mapper)
        if name in by_name:
            merged[by_name[name]] = item
        else:
            by_name[name] = len(merged)
            merged.append(item)
    return merged


def missing_ldap_user_mappers(
    existing: Optional[list[Mapping[str, Any]]] = None,
    desired: Optional[list[Mapping[str, Any]]] = None,
) -> list[dict[str, Any]]:
    """Return desired mappers whose names are not already present."""
    present = {_mapper_name(item).lower() for item in (existing or []) if _mapper_name(item)}
    missing = []
    for mapper in desired or []:
        name = _mapper_name(mapper)
        if name and name.lower() not in present:
            missing.append(dict(mapper))
    return missing


def ldap_mapper_readiness(
    existing: Optional[list[Mapping[str, Any]]] = None,
    ldap_config: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Report whether required default mappers, including username, exist."""
    required = required_ldap_user_mapper_names(ldap_config)
    present = [_mapper_name(item) for item in (existing or []) if _mapper_name(item)]
    present_lower = {name.lower() for name in present}
    missing = [name for name in required if name.lower() not in present_lower]
    return {
        "ready": not missing,
        "required": required,
        "present": present,
        "missing": missing,
        "username_mapper_present": "username" in present_lower,
    }


def parse_ldap_sync_result(
    status_code: Any = 0,
    payload: Any = None,
) -> dict[str, Any]:
    """Interpret a Keycloak user-storage sync response.

    HTTP 200/204 is not success when ``failed`` is greater than zero.
    Zero added/updated/removed with failed 0 is success (empty or already
    synchronized directory).
    """
    body = payload if isinstance(payload, Mapping) else {}
    status_text = _s(body.get("status") or body.get("statusText") or "")

    def _count(key: str) -> int:
        raw = body.get(key)
        if raw is None or raw == "":
            return 0
        try:
            return int(raw)
        except (TypeError, ValueError):
            return 0

    failed = _count("failed")
    if failed == 0 and status_text:
        match = re.search(r"(\d+)\s+failed", status_text, flags=re.IGNORECASE)
        if match:
            failed = int(match.group(1))
    added = _count("added")
    updated = _count("updated")
    removed = _count("removed")
    http_ok = int(status_code or 0) in {200, 204}
    return {
        "http_ok": http_ok,
        "http_status": int(status_code or 0),
        "added": added,
        "updated": updated,
        "removed": removed,
        "failed": failed,
        "imported": added + updated,
        "status": status_text,
        "ok": http_ok and failed == 0,
    }


def generated_ldap_user_mappers(
    ldap_config: Optional[Mapping[str, Any]] = None,
    extra: Optional[list[Mapping[str, Any]]] = None,
) -> list[dict[str, Any]]:
    """Defaults plus explicit extras for generated vault ``ldap_user_mappers``."""
    extras = extra if isinstance(extra, list) else []
    return merge_ldap_user_mappers(keycloak_default_ldap_user_mappers(ldap_config), extras)
