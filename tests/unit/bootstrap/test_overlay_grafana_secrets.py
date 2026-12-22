"""Grafana nested credentials must land in vault_grafana.yml, not vars_grafana.yml."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
FILES = ROOT / "roles/bootstrap_generate_env_vars/files"
OVERLAY = FILES / "overlay_preflight_component_values.py"
GATE = ROOT / "roles/bootstrap_generate_playbook_repo/files/ado_credential_gate.py"
TOPOLOGY = FILES / "ado_topology.py"

# Realistic-looking values. The credential gate treats "fake"/"synthetic" as fixtures.
ADMIN = "GrafanaAdm1nPass99"
OIDC_SECRET = "OidcClientSecretValue32ab"
SMTP = "SmtpPassw0rdValue88"
API_KEY = "GrafanaApiKeyValue99x"
PG = "PostgresPassw0rd77"
BEARER = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJzdWIiOiJncmFmYW5hLXByb21ldGhldXMifQ."
    "c2lnbmF0dXJlR3JhZmFuYVByb21ldGhldXM"
)
VAULT_PASS = "unit-vault-pass-grafana"


def grafana_preflight(*, aap_enabled=True):
    return {
        "environment": "dev",
        "components": ["openshift"],
        "component_apps": {"openshift": ["grafana"]},
        "component_options": {"grafana": ["install", "datasources", "oidc", "email"]},
        "aap": {"enabled": aap_enabled},
        "openshift": {"apps_domain": "apps.example.test"},
        "vault": {"encrypt": True, "encrypt_topology": True},
        "component_config": {
            "grafana": {
                "hostname": "grafana.apps.example.test",
                "admin_password": ADMIN,
                "api_key": API_KEY,
                "database_type": "postgres",
                "database_provision": False,
                "postgres_password": PG,
                "email": {
                    "enabled": True,
                    "smtp_host": "smtp.example.test",
                    "smtp_port": "587",
                    "smtp_user": "grafana",
                    "smtp_password": SMTP,
                    "from_address": "grafana@example.test",
                    "from_name": "Grafana",
                },
                "oidc": {
                    "enabled": True,
                    "keycloak_mode": "manual",
                    "client_id": "grafana-client",
                    "client_secret": OIDC_SECRET,
                    "client_secret_manual": True,
                    "issuer": "https://sso.example.test/realms/corp",
                    "issuer_manual": True,
                    "admin_password": "ShouldNotLandInVars99",
                },
                "datasources": [
                    {
                        "name": "Openshift-Dev",
                        "prometheus_url": "https://thanos.example.test",
                        "bearer_token": BEARER,
                    }
                ],
            }
        },
    }


def run_overlay(tmp_path, preflight):
    env_dir = tmp_path / "group_vars" / "all" / "dev"
    env_dir.mkdir(parents=True)
    (env_dir / "vars_grafana.yml").write_text("---\n{}\n", encoding="utf-8")
    (env_dir / "vault_grafana.yml").write_text("---\n{}\n", encoding="utf-8")
    preflight_path = tmp_path / "preflight.json"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(OVERLAY)],
        env={
            **os.environ,
            "ADO_PREFLIGHT_JSON": str(preflight_path),
            "ADO_ENV_DIR": str(env_dir),
            "ADO_SELECTED_COMPONENTS": json.dumps(["grafana"]),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return result, env_dir


def load(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def vault_ref(name: str) -> str:
    return "{{ " + name + " }}"


def assert_no_plaintext_secrets(text: str):
    for secret in (ADMIN, OIDC_SECRET, SMTP, API_KEY, PG, BEARER, "ShouldNotLandInVars99"):
        assert secret not in text


def test_grafana_nested_secrets_are_vaulted_in_both_aap_modes(tmp_path):
    for aap_enabled in (True, False):
        case_dir = tmp_path / ("aap" if aap_enabled else "noaap")
        case_dir.mkdir()
        result, env_dir = run_overlay(case_dir, grafana_preflight(aap_enabled=aap_enabled))
        assert result.returncode == 0, result.stderr
        vars_text = (env_dir / "vars_grafana.yml").read_text(encoding="utf-8")
        vault = load(env_dir / "vault_grafana.yml")
        grafana_vars = load(env_dir / "vars_grafana.yml")
        assert_no_plaintext_secrets(vars_text)
        assert grafana_vars["oidc"]["client_secret"] == vault_ref(
            "vault_grafana_oidc_client_secret"
        )
        assert grafana_vars["grafana_datasources"][0]["bearer_token"] == vault_ref(
            "vault_grafana_ds_0_bearer_token"
        )
        assert grafana_vars["datasources"][0]["bearer_token"] == vault_ref(
            "vault_grafana_ds_0_bearer_token"
        )
        assert grafana_vars["grafana_email"]["password"] == vault_ref(
            "vault_grafana_smtp_password"
        )
        assert grafana_vars["grafana_api_key"] == vault_ref("vault_grafana_api_key")
        assert grafana_vars["grafana_admin_password"] == vault_ref(
            "vault_grafana_admin_password"
        )
        nested = grafana_vars["component_config"]["grafana"]
        assert nested["oidc"]["client_secret"] == vault_ref(
            "vault_grafana_oidc_client_secret"
        )
        assert nested["datasources"][0]["bearer_token"] == vault_ref(
            "vault_grafana_ds_0_bearer_token"
        )
        assert "admin_password" not in (grafana_vars.get("oidc") or {})
        assert vault["vault_grafana_oidc_client_secret"] == OIDC_SECRET
        assert vault["vault_grafana_ds_0_bearer_token"] == BEARER
        assert vault["vault_grafana_smtp_password"] == SMTP
        assert vault["vault_grafana_api_key"] == API_KEY
        assert vault["vault_grafana_admin_password"] == ADMIN
        assert vault["vault_grafana_postgres_password"] == PG


def test_grafana_roles_resolve_vault_references(tmp_path):
    result, env_dir = run_overlay(tmp_path, grafana_preflight())
    assert result.returncode == 0, result.stderr
    pass_file = tmp_path / "vault-pass"
    pass_file.write_text(VAULT_PASS + "\n", encoding="utf-8")
    encrypted = subprocess.run(
        [
            "ansible-vault",
            "encrypt",
            "--vault-password-file",
            str(pass_file),
            str(env_dir / "vault_grafana.yml"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert encrypted.returncode == 0, encrypted.stderr
    play = tmp_path / "resolve.yml"
    play.write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "localhost",
                    "gather_facts": False,
                    "vars_files": [
                        str(env_dir / "vault_grafana.yml"),
                        str(env_dir / "vars_grafana.yml"),
                    ],
                    "tasks": [
                        {
                            "ansible.builtin.assert": {
                                "that": [
                                    "oidc.client_secret == vault_grafana_oidc_client_secret",
                                    "grafana_datasources[0].bearer_token == vault_grafana_ds_0_bearer_token",
                                    "grafana_email.password == vault_grafana_smtp_password",
                                    "grafana_api_key == vault_grafana_api_key",
                                    "grafana_admin_password == vault_grafana_admin_password",
                                    "grafana_postgres_password == vault_grafana_postgres_password",
                                ]
                            },
                            "no_log": True,
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    resolved = subprocess.run(
        [
            "ansible-playbook",
            "-i",
            "localhost,",
            str(play),
            "--vault-password-file",
            str(pass_file),
        ],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "ANSIBLE_LOCAL_TEMP": str(tmp_path / "ansible-tmp")},
    )
    assert resolved.returncode == 0, resolved.stdout + resolved.stderr
    assert OIDC_SECRET not in resolved.stdout
    assert BEARER not in resolved.stdout


def _encrypt_remaining_vault_files(env_dir, pass_file):
    for vault_file in sorted(env_dir.glob("vault_*.yml")):
        text = vault_file.read_text(encoding="utf-8")
        if text.lstrip().startswith("$ANSIBLE_VAULT"):
            continue
        encrypted = subprocess.run(
            [
                "ansible-vault",
                "encrypt",
                "--vault-password-file",
                str(pass_file),
                str(vault_file),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert encrypted.returncode == 0, encrypted.stderr
        assert vault_file.read_text(encoding="utf-8").startswith("$ANSIBLE_VAULT")


def test_credential_gate_accepts_generated_grafana_vars(tmp_path):
    for aap_enabled in (True, False):
        case_dir = tmp_path / ("aap" if aap_enabled else "noaap")
        case_dir.mkdir()
        result, env_dir = run_overlay(
            case_dir, grafana_preflight(aap_enabled=aap_enabled)
        )
        assert result.returncode == 0, result.stderr
        pass_file = case_dir / "vault-pass"
        pass_file.write_text(VAULT_PASS + "\n", encoding="utf-8")
        frozen = subprocess.run(
            [
                sys.executable,
                str(TOPOLOGY),
                "freeze",
                "--env-dir",
                str(env_dir),
                "--vault-password-file",
                str(pass_file),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert frozen.returncode == 0, frozen.stderr
        _encrypt_remaining_vault_files(env_dir, pass_file)
        repo = case_dir / "repo"
        dest = repo / "group_vars" / "all" / "dev"
        dest.mkdir(parents=True)
        for path in env_dir.iterdir():
            dest.joinpath(path.name).write_bytes(path.read_bytes())
        hooks = repo / ".githooks"
        hooks.mkdir()
        (hooks / "ado_credential_gate.py").write_bytes(GATE.read_bytes())
        (hooks / "ado_topology_rules.py").write_bytes(
            (GATE.parent / "ado_topology_rules.py").read_bytes()
        )
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        scanned = subprocess.run(
            [sys.executable, str(GATE), "--repo", str(repo), "--profile", "repo"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert scanned.returncode == 0, scanned.stdout + scanned.stderr
        vars_text = (dest / "vars_grafana.yml").read_text(encoding="utf-8")
        assert_no_plaintext_secrets(vars_text)
        assert BEARER not in scanned.stdout + scanned.stderr
        assert OIDC_SECRET not in scanned.stdout + scanned.stderr
        if (dest / "vars_rhbk.yml").exists():
            rhbk_text = (dest / "vars_rhbk.yml").read_text(encoding="utf-8")
            assert "ShouldNotLandInVars99" not in rhbk_text
            assert OIDC_SECRET not in rhbk_text


def test_grafana_oidc_discovery_does_not_write_plaintext_credentials(tmp_path):
    rhbk_admin = "RhbkAdminPass99xx"
    preflight = grafana_preflight(aap_enabled=False)
    preflight["component_config"]["grafana"]["oidc"] = {
        "enabled": True,
        "keycloak_mode": "configured",
        "client_id": "grafana-client",
        "client_secret": OIDC_SECRET,
        "retrieve_client_secret": True,
    }
    preflight["component_config"]["rhbk"] = {
        "hostname": "keycloak.apps.example.test",
        "realm": "rhdev",
        "admin_user": "admin",
        "admin_password": rhbk_admin,
    }
    result, env_dir = run_overlay(tmp_path, preflight)
    assert result.returncode == 0, result.stderr
    vars_text = (env_dir / "vars_grafana.yml").read_text(encoding="utf-8")
    assert_no_plaintext_secrets(vars_text)
    assert rhbk_admin not in vars_text
    grafana_vars = load(env_dir / "vars_grafana.yml")
    assert "admin_password" not in (grafana_vars.get("oidc") or {})
    assert grafana_vars["oidc"]["client_secret"] == vault_ref(
        "vault_grafana_oidc_client_secret"
    )
    if (env_dir / "vars_rhbk.yml").exists():
        rhbk_vars_text = (env_dir / "vars_rhbk.yml").read_text(encoding="utf-8")
        assert rhbk_admin not in rhbk_vars_text
        assert OIDC_SECRET not in rhbk_vars_text
    vault = load(env_dir / "vault_grafana.yml")
    assert vault["vault_grafana_oidc_client_secret"] == OIDC_SECRET
    if (env_dir / "vault_rhbk.yml").exists():
        rhbk_vault = load(env_dir / "vault_rhbk.yml")
        assert rhbk_vault.get("vault_rhbk_admin_password") == rhbk_admin
