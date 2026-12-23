"""Unit tests for static import graph resolution (parse ≠ authorize)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
HELPER = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/resolve_static_playbook_imports.py"
)
SEEDS = ROOT / "roles/bootstrap_generate_playbook_repo/files/playbooks"
DEFAULTS = ROOT / "roles/bootstrap_generate_playbook_repo/defaults/main.yml"

sys.path.insert(0, str(HELPER.parent))
import resolve_static_playbook_imports as rsi  # noqa: E402


def _full_catalog() -> list[dict]:
    data = yaml.safe_load(DEFAULTS.read_text(encoding="utf-8"))
    return list(data["bootstrap_generate_playbook_repo_generated_playbooks"])


def test_grafana_orchestrate_closure_includes_all_static_children() -> None:
    orch = SEEDS / "grafana" / "ado-grafana-orchestrate-bootstrap.yml"
    text = orch.read_text(encoding="utf-8")
    assert "ansible.builtin.import_playbook:" in text
    closure = rsi.resolve_closure([orch], SEEDS)
    names = {p.name for p in closure}
    assert "ado-grafana-orchestrate-bootstrap.yml" in names
    for required in (
        "ado-deploy-install-bootstrap.yml",
        "ado-install-grafana-standalone-bootstrap.yml",
        "ado-deploy-oidc-bootstrap.yml",
        "ado-deploy-email-bootstrap.yml",
        "ado-deploy-datasource-bootstrap.yml",
        "ado-deploy-folders-bootstrap.yml",
        "ado-deploy-dashboards-bootstrap.yml",
        "ado-deploy-alerts-bootstrap.yml",
        "ado-create-custom-route.yml",
    ):
        assert required in names, f"missing {required} in {sorted(names)}"


def test_rhbk_orchestrate_closure_includes_all_static_children() -> None:
    orch = SEEDS / "rhbk" / "ado-rhbk-orchestrate-bootstrap.yml"
    closure = rsi.resolve_closure([orch], SEEDS)
    names = {p.name for p in closure}
    assert "ado-rhbk-orchestrate-bootstrap.yml" in names
    for required in (
        "ado-deploy-and-configure-bootstrap.yml",
        "ado-install-rhbk-standalone-bootstrap.yml",
        "ado-manage-realm-bootstrap.yml",
        "ado-realm-bootstrap.yml",
        "ado-manage-entraid-idp.yml",
        "ado-manage-client-scope-bootstrap.yml",
        "ado-setup-mapper-bootstrap.yml",
        "ado-manage-client-bootstrap.yml",
        "ado-rhbk-login-events-exporter-bootstrap.yml",
        "ado-rhbk-api-pre_tasks.yml",
    ):
        assert required in names, f"missing {required} in {sorted(names)}"


def test_expand_marks_only_missing_rows_as_parse_dependency() -> None:
    catalog = _full_catalog()
    selected = [
        item
        for item in catalog
        if item["dest"]
        in (
            "playbooks/rhbk/ado-rhbk-orchestrate-bootstrap.yml",
            "playbooks/rhbk/ado-deploy-and-configure-bootstrap.yml",
            "playbooks/rhbk/ado-manage-realm-bootstrap.yml",
            "playbooks/rhbk/ado-enable-realm-bootstrap.yml",
            "playbooks/rhbk/ado-rhbk-api-pre_tasks.yml",
        )
    ]
    expanded = rsi.expand_selected_with_parse_deps(selected, catalog, SEEDS)
    by_dest = {item["dest"]: item for item in expanded}
    assert by_dest[
        "playbooks/rhbk/ado-deploy-and-configure-bootstrap.yml"
    ].get("parse_dependency") is False
    assert by_dest[
        "playbooks/rhbk/ado-manage-realm-bootstrap.yml"
    ].get("parse_dependency") is False
    standalone = by_dest["playbooks/rhbk/ado-install-rhbk-standalone-bootstrap.yml"]
    assert standalone.get("parse_dependency") is True
    federation = by_dest["playbooks/rhbk/ado-realm-bootstrap.yml"]
    assert federation.get("parse_dependency") is True


def test_validate_generated_import_graph_detects_missing_child(tmp_path: Path) -> None:
    rhbk = tmp_path / "playbooks" / "rhbk"
    rhbk.mkdir(parents=True)
    orch = rhbk / "ado-rhbk-orchestrate-bootstrap.yml"
    orch.write_text(
        SEEDS.joinpath("rhbk/ado-rhbk-orchestrate-bootstrap.yml").read_text(
            encoding="utf-8"
        ),
        encoding="utf-8",
    )
    # Intentionally omit children — previous defective generation shape.
    errors = rsi.validate_generated_import_graph(tmp_path / "playbooks", [orch])
    assert errors, "defective repo must fail import-graph validation"
    assert any("ado-install-rhbk-standalone-bootstrap.yml" in e for e in errors)


def test_expand_cli_roundtrip(tmp_path: Path) -> None:
    catalog = _full_catalog()
    selected = [
        item
        for item in catalog
        if item["dest"] == "playbooks/rhbk/ado-rhbk-orchestrate-bootstrap.yml"
    ]
    selected_path = tmp_path / "selected.json"
    catalog_path = tmp_path / "catalog.json"
    out_path = tmp_path / "out.json"
    selected_path.write_text(json.dumps(selected), encoding="utf-8")
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    rc = rsi.main(
        [
            "expand",
            "--selected",
            str(selected_path),
            "--catalog",
            str(catalog_path),
            "--seeds-root",
            str(SEEDS),
            "--output",
            str(out_path),
        ]
    )
    assert rc == 0
    expanded = json.loads(out_path.read_text(encoding="utf-8"))
    dests = {item["dest"] for item in expanded}
    assert "playbooks/rhbk/ado-deploy-and-configure-bootstrap.yml" in dests
    assert expanded[0]["parse_dependency"] is False
    assert all(
        item.get("parse_dependency") is True
        for item in expanded
        if item["dest"] != "playbooks/rhbk/ado-rhbk-orchestrate-bootstrap.yml"
    )
