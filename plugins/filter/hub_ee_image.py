# Copyright: Contributors to the Automation Development Office project
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""Hub EE image equivalence helpers.

Do not compare docker-archive top-level Digest to a registry manifest Digest —
those formats often differ even for the same image. Prefer layer digests plus
architecture/OS and runtime image configuration (Env, Cmd, Entrypoint, User,
…). Classify skopeo inspect failures so auth errors are not treated as a
missing image.
"""

from __future__ import annotations

import json
import re
from typing import Any


DOCUMENTATION = r"""
  name: hub_ee_image
  short_description: Hub EE image equivalence and inspect classification
  version_added: "2.1.4"
  description:
    - Filters for comparing skopeo inspect documents and classifying inspect errors.
  options: {}
"""

EXAMPLES = r"""
  equivalent: "{{ src_inspect | infra.automation_development_office.hub_ee_images_equivalent(dest_inspect) }}"
  kind: "{{ stderr | infra.automation_development_office.hub_ee_inspect_error_kind }}"
"""

RETURN = r"""
  _value:
    description: Filter result
    type: raw
"""


# Runtime/config fields from skopeo inspect (top-level or nested under Config).
# Digest is intentionally excluded — archive vs registry manifests disagree.
_CONFIG_LIST_KEYS = (
    "Env",
    "Cmd",
    "Entrypoint",
    "Shell",
)
_CONFIG_SCALAR_KEYS = (
    "User",
    "WorkingDir",
    "StopSignal",
)
_CONFIG_MAP_KEYS = (
    "Labels",
    "Volumes",
    "ExposedPorts",
)


def _as_dict(value: Any) -> dict:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", errors="replace")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _layers(doc: dict) -> list[str]:
    layers = doc.get("Layers")
    if not isinstance(layers, list):
        return []
    out = []
    for item in layers:
        text = str(item or "").strip()
        if text:
            out.append(text)
    return out


def _config_root(doc: dict) -> dict:
    """Merge top-level inspect fields with nested Config when present."""
    nested = doc.get("Config")
    if isinstance(nested, dict) and nested:
        merged = dict(nested)
        for key in (
            *_CONFIG_LIST_KEYS,
            *_CONFIG_SCALAR_KEYS,
            *_CONFIG_MAP_KEYS,
        ):
            if key in doc and doc.get(key) not in (None, "", [], {}):
                merged[key] = doc[key]
        return merged
    return doc


def _norm_list(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else None
    if not isinstance(value, list):
        return None
    out = [str(item).strip() for item in value if str(item).strip()]
    return out or None


def _norm_scalar(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _norm_map(value: Any) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        return None
    out = {}
    for key, item in value.items():
        k = str(key).strip()
        if not k:
            continue
        if item is None or item is True:
            out[k] = ""
        else:
            out[k] = str(item).strip()
    return out or None


def _runtime_config_identity(doc: dict) -> dict[str, Any]:
    """Stable subset of image config used for equivalence (not Digest)."""
    cfg = _config_root(doc)
    identity: dict[str, Any] = {}
    for key in _CONFIG_LIST_KEYS:
        normalized = _norm_list(cfg.get(key))
        if normalized is not None:
            identity[key] = normalized
    for key in _CONFIG_SCALAR_KEYS:
        normalized = _norm_scalar(cfg.get(key))
        if normalized is not None:
            identity[key] = normalized
    for key in _CONFIG_MAP_KEYS:
        normalized = _norm_map(cfg.get(key))
        if normalized is not None:
            identity[key] = normalized
    return identity


def _configs_equivalent(source: dict, dest: dict) -> bool:
    """True when runtime configs match for every key present on either side.

    Missing-on-both is fine. Present-on-one / differing values are not
    equivalent — identical Layers alone must not skip upload when Env/CMD/
    ENTRYPOINT/USER (etc.) differ.
    """
    src_id = _runtime_config_identity(source)
    dest_id = _runtime_config_identity(dest)
    keys = set(src_id) | set(dest_id)
    for key in keys:
        if key not in src_id or key not in dest_id:
            return False
        if src_id[key] != dest_id[key]:
            return False
    return True


def hub_ee_images_equivalent(source_inspect: Any, dest_inspect: Any) -> bool:
    """Return True when source and destination describe the same image.

    Requires matching Architecture (and Os when both set), an identical
    ordered Layers list, and matching runtime configuration (Env, Cmd,
    Entrypoint, User, WorkingDir, Labels, …). Top-level Digest is ignored
    because archive vs registry manifests often disagree.
    """
    source = _as_dict(source_inspect)
    dest = _as_dict(dest_inspect)
    if not source or not dest:
        return False

    src_layers = _layers(source)
    dest_layers = _layers(dest)
    if not src_layers or not dest_layers:
        return False
    if src_layers != dest_layers:
        return False

    src_arch = str(source.get("Architecture") or "").strip().lower()
    dest_arch = str(dest.get("Architecture") or "").strip().lower()
    if src_arch and dest_arch and src_arch != dest_arch:
        return False

    src_os = str(source.get("Os") or source.get("os") or "").strip().lower()
    dest_os = str(dest.get("Os") or dest.get("os") or "").strip().lower()
    if src_os and dest_os and src_os != dest_os:
        return False

    if not _configs_equivalent(source, dest):
        return False

    return True


_AUTH_RE = re.compile(
    r"(?i)(\b401\b|\b403\b|unauthorized|authentication required|denied|forbidden)"
)
_MISSING_RE = re.compile(
    r"(?i)(manifest unknown|not found|\b404\b|no such|does not exist|name unknown)"
)


def hub_ee_inspect_error_kind(stderr_or_message: Any) -> str:
    """Classify skopeo inspect failure text: auth | missing | other."""
    text = str(stderr_or_message or "")
    if _AUTH_RE.search(text):
        return "auth"
    if _MISSING_RE.search(text):
        return "missing"
    return "other"


class FilterModule:
    def filters(self):
        return {
            "hub_ee_images_equivalent": hub_ee_images_equivalent,
            "hub_ee_inspect_error_kind": hub_ee_inspect_error_kind,
        }
