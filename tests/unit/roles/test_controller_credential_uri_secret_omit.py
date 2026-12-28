"""Contoller credential URI updates must never empty stored secrets."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CRED_URI = ROOT / "roles/bootstrap_controller/tasks/ensure_controller_credential_uri.yml"


def _should_include_input(value) -> bool:
    """Mirror ensure_controller_credential_uri.yml update-input when-clause."""
    if not isinstance(value, str):
        return True
    if len(value) == 0:
        return False
    if value in ("$encrypted$", "[redacted]"):
        return False
    if value and all(ch == "*" for ch in value):
        return False
    return True


def test_omit_empty_and_masked_secret_values() -> None:
    assert _should_include_input("") is False
    assert _should_include_input("$encrypted$") is False
    assert _should_include_input("[redacted]") is False
    assert _should_include_input("********") is False
    assert _should_include_input("real-secret") is True
    assert _should_include_input(False) is True  # verify_ssl etc.


def test_task_file_encodes_secret_omit_guards() -> None:
    text = CRED_URI.read_text(encoding="utf-8")
    assert "Never overwrite stored secrets" in text
    assert "$encrypted$" in text
    assert "[redacted]" in text
    assert r"^\\*+$" in text or "^*+$" in text
    assert "bootstrap_controller_cred_uri_update_inputs" in text
