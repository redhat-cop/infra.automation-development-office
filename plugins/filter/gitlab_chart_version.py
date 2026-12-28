# Copyright: Contributors to the Automation Development Office project
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
"""GitLab chart version discovery helpers.

The GitLab Operator admission webhook is the authoritative source of supported
chart versions. The CRD only checks that ``spec.chart.version`` is semver.
"""

from __future__ import annotations

import re
from typing import Any


DOCUMENTATION = r"""
  name: gitlab_chart_version
  short_description: Parse and select GitLab Operator chart versions
  version_added: "2.1.4"
  description:
    - Parse the supported chart versions returned by the GitLab admission webhook.
    - Choose a chart version without upgrading or downgrading an installed GitLab.
  options: {}
"""

EXAMPLES = r"""
  supported: "{{ webhook_message | infra.automation_development_office.gitlab_chart_supported_versions }}"
  resolved: >-
    {{
      requested
      | infra.automation_development_office.gitlab_chart_resolve(installed, supported)
    }}
"""

RETURN = r"""
  _value:
    description: Filter result
    type: raw
"""

_VERSION_RE = re.compile(r"\b(\d+\.\d+\.\d+)\b")
_LIST_RE = re.compile(
    r"please use one of the following:\s*([0-9][0-9.,\s]*)",
    re.IGNORECASE,
)
_AUTO = {"", "auto", "detect", "latest"}


def _version_key(version: str) -> tuple[int, int, int]:
    major, minor, patch = version.split(".")
    return int(major), int(minor), int(patch)


def gitlab_chart_supported_versions(message: Any) -> list[str]:
    """Return supported chart versions named by the admission webhook."""
    text = str(message or "")
    match = _LIST_RE.search(text)
    if not match:
        return []
    found = []
    for version in _VERSION_RE.findall(match.group(1)):
        if version not in found:
            found.append(version)
    return sorted(found, key=_version_key)


def gitlab_chart_newest(versions: Any) -> str:
    items = [str(item) for item in (versions or []) if str(item).strip()]
    if not items:
        return ""
    return sorted(items, key=_version_key)[-1]


def gitlab_chart_is_auto(requested: Any) -> bool:
    return str(requested or "").strip().lower() in _AUTO


def gitlab_chart_resolve(
    requested: Any,
    installed: Any = "",
    supported: Any = None,
) -> dict[str, Any]:
    """Resolve the chart version for one GitLab install.

    An existing GitLab keeps its installed chart version. Automatic mode on a
    fresh install selects the newest supported version. An explicit version is
    accepted only when discovery listed it.
    """
    requested_text = str(requested or "").strip()
    installed_text = str(installed or "").strip()
    versions = [str(item) for item in (supported or []) if str(item).strip()]
    auto = gitlab_chart_is_auto(requested_text)

    if installed_text:
        if auto or requested_text == installed_text:
            return {
                "ok": True,
                "version": installed_text,
                "mode": "preserve",
                "reason": (
                    "GitLab is already installed with chart version "
                    f"{installed_text}. ADO keeps that version."
                ),
            }
        return {
            "ok": False,
            "version": "",
            "mode": "preserve",
            "reason": (
                "GitLab is already installed with chart version "
                f"{installed_text}. The requested version {requested_text} "
                "would upgrade or downgrade that instance. Leave Chart Version "
                "on automatic discovery, or set it to the installed version."
            ),
        }

    if not versions:
        return {
            "ok": False,
            "version": "",
            "mode": "discover",
            "reason": (
                "The GitLab Operator did not return the chart versions it "
                "supports. Confirm the operator is ready, then rerun. ADO does "
                "not guess a chart version."
            ),
        }

    if auto:
        newest = gitlab_chart_newest(versions)
        return {
            "ok": True,
            "version": newest,
            "mode": "auto",
            "reason": (
                f"Selected GitLab chart version {newest} from the versions "
                "supported by the installed operator."
            ),
        }

    if requested_text in versions:
        return {
            "ok": True,
            "version": requested_text,
            "mode": "explicit",
            "reason": (
                f"GitLab chart version {requested_text} is supported by the "
                "installed operator."
            ),
        }

    return {
        "ok": False,
        "version": "",
        "mode": "explicit",
        "reason": (
            f"GitLab chart version {requested_text} is not supported by the "
            "installed operator. Supported versions: "
            + ", ".join(versions)
            + "."
        ),
    }


class FilterModule:
    def filters(self):
        return {
            "gitlab_chart_supported_versions": gitlab_chart_supported_versions,
            "gitlab_chart_newest": gitlab_chart_newest,
            "gitlab_chart_is_auto": gitlab_chart_is_auto,
            "gitlab_chart_resolve": gitlab_chart_resolve,
        }
