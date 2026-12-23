"""Unit tests for local_components pure helpers.

Regression coverage that used to live only in the removed
``integration_local_components`` Molecule scenario.
"""
from __future__ import annotations

import importlib.util
import textwrap
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
_MODULE_PATH = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/local_components.py"
)
_REAL_ORCH = (
    ROOT
    / "roles/bootstrap_generate_playbook_repo/files/playbooks/rhbk"
    / "ado-rhbk-orchestrate-bootstrap.yml"
)
_CONTROLLER = ROOT / "roles/bootstrap_controller"
_SPEC = importlib.util.spec_from_file_location("local_components", _MODULE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
local_components = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(local_components)


CATALOGUE = [
    {"dest": "playbooks/cert-manager/ado-deploy-and-configure-bootstrap.yml"},
    {"dest": "playbooks/cert-manager/ado-configure-idm-acme-clusterissuer.yml"},
    {
        "dest": (
            "playbooks/cert-manager/"
            "ado-install-and-configure-awspca-bootstrap.yml"
        )
    },
    {
        "dest": (
            "playbooks/cert-manager/"
            "ado-update-default-ingress-cert-bootstrap.yml"
        )
    },
]


def test_filter_cert_manager_default_mode_keeps_core_only() -> None:
    kept = local_components.filter_cert_manager(CATALOGUE, mode="cert")
    dests = [item["dest"] for item in kept]
    assert dests == [
        "playbooks/cert-manager/ado-deploy-and-configure-bootstrap.yml",
    ]


def test_filter_cert_manager_idm_acme_includes_issuer() -> None:
    kept = local_components.filter_cert_manager(CATALOGUE, mode="idm_acme")
    dests = [item["dest"] for item in kept]
    assert "ado-configure-idm-acme-clusterissuer.yml" in dests[1]
    assert all("awspca" not in dest for dest in dests)


def test_filter_cert_manager_aws_pca_and_ingress() -> None:
    kept = local_components.filter_cert_manager(
        CATALOGUE,
        mode="aws_pca",
        update_default_ingress=True,
    )
    dests = [item["dest"] for item in kept]
    assert any("awspca" in dest for dest in dests)
    assert any("update-default-ingress" in dest for dest in dests)
    assert all("idm-acme" not in dest for dest in dests)


def test_workflow_playbooks_expands_nested_workflow() -> None:
    names = {
        "ADO | Deploy RHBK": "playbooks/rhbk/ado-deploy-and-configure-bootstrap.yml",
        "ADO | Configure OAuth": "playbooks/openshift/ado-configure-oauth-bootstrap.yml",
    }
    workflows = {
        "ADO | RHBK Workflow": {
            "simplified_workflow_nodes": [
                {
                    "identifier": "deploy",
                    "unified_job_template": "ADO | Deploy RHBK",
                    "success_nodes": ["oauth"],
                },
                {
                    "identifier": "oauth",
                    "unified_job_template": "ADO | Configure OAuth",
                },
            ]
        }
    }
    playbooks = local_components._workflow_playbooks(
        "ADO | RHBK Workflow",
        names,
        workflows,
    )
    assert playbooks == {
        "playbooks/rhbk/ado-deploy-and-configure-bootstrap.yml",
        "playbooks/openshift/ado-configure-oauth-bootstrap.yml",
    }


def test_workflow_playbooks_cycle_safe() -> None:
    names = {}
    workflows = {
        "A": {
            "simplified_workflow_nodes": [
                {"unified_job_template": "B"},
            ]
        },
        "B": {
            "simplified_workflow_nodes": [
                {"unified_job_template": "A"},
            ]
        },
    }
    assert local_components._workflow_playbooks("A", names, workflows) == set()


def test_is_day2_helper_detects_enable_realm() -> None:
    assert local_components.is_day2_helper(
        "playbooks/rhbk/ado-enable-realm-bootstrap.yml",
        "ADO | Enable Realm",
    )
    assert not local_components.is_day2_helper(
        "playbooks/rhbk/ado-deploy-and-configure-bootstrap.yml",
        "ADO | Deploy RHBK",
    )


def test_order_selected_respects_hard_edges_and_selection_ties() -> None:
    edges = {
        "playbooks/b.yml": {"playbooks/a.yml"},
    }
    by_id = {
        "playbooks/a.yml": {"id": "playbooks/a.yml", "title": "A"},
        "playbooks/b.yml": {"id": "playbooks/b.yml", "title": "B"},
        "playbooks/c.yml": {"id": "playbooks/c.yml", "title": "C"},
    }
    # c before a in selection, but a must still run before b.
    ordered = local_components.order_selected(
        ["playbooks/c.yml", "playbooks/b.yml", "playbooks/a.yml"],
        by_id,
        edges,
    )
    ids = [step["id"] for step in ordered]
    assert ids.index("playbooks/a.yml") < ids.index("playbooks/b.yml")
    assert ids[0] == "playbooks/c.yml"


def test_is_runnable_play_hosts_short_form_and_fqcn() -> None:
    assert local_components._is_runnable_play({"hosts": "localhost", "tasks": []})
    assert local_components._is_runnable_play(
        {"import_playbook": "child.yml"}
    )
    assert local_components._is_runnable_play(
        {"ansible.builtin.import_playbook": "child.yml"}
    )
    assert local_components._is_runnable_play(
        {
            "name": "mixed",
            "hosts": "all",
            "import_playbook": "ignored-when-hosts-present.yml",
        }
    )


def test_is_runnable_play_rejects_task_fragments_and_junk() -> None:
    assert not local_components._is_runnable_play(
        {"name": "Resolve vars", "ansible.builtin.include_role": {"name": "x"}}
    )
    assert not local_components._is_runnable_play([])
    assert not local_components._is_runnable_play("hosts")
    assert not local_components._is_runnable_play(None)
    assert not local_components._is_runnable_play(
        {"ansible.builtin.import_tasks": "tasks.yml"}
    )


def test_build_includes_fqcn_import_and_excludes_task_file(tmp_path: Path) -> None:
    """Shared discovery: FQCN parent + hosts children; task files stay out."""
    repo = tmp_path / "repo"
    (repo / "playbooks" / "rhbk").mkdir(parents=True)
    orch_dest = "playbooks/rhbk/ado-rhbk-orchestrate-bootstrap.yml"
    (repo / orch_dest).write_text(_REAL_ORCH.read_text(encoding="utf-8"), encoding="utf-8")
    child_hosts = "playbooks/rhbk/ado-deploy-and-configure-bootstrap.yml"
    (repo / child_hosts).write_text(
        textwrap.dedent(
            """\
            ---
            - name: Deploy
              hosts: localhost
              gather_facts: false
              tasks:
                - ansible.builtin.debug:
                    msg: ok
            """
        ),
        encoding="utf-8",
    )
    short_import = "playbooks/rhbk/short-import.yml"
    (repo / short_import).write_text(
        textwrap.dedent(
            """\
            ---
            - name: Short import
              import_playbook: ado-deploy-and-configure-bootstrap.yml
            """
        ),
        encoding="utf-8",
    )
    task_file = "playbooks/rhbk/ado-rhbk-api-pre_tasks.yml"
    (repo / task_file).write_text(
        textwrap.dedent(
            """\
            ---
            - name: Not a play
              ansible.builtin.debug:
                msg: fragment
            """
        ),
        encoding="utf-8",
    )
    malformed = "playbooks/rhbk/broken.yml"
    (repo / malformed).write_text("not: [valid: yaml: {{\n", encoding="utf-8")

    catalogue = [
        {"dest": orch_dest, "app": "rhbk_orchestrate"},
        {"dest": child_hosts, "app": "rhbk"},
        {"dest": short_import, "app": "rhbk"},
        {"dest": task_file, "app": "rhbk"},
    ]
    # Malformed path is omitted from catalogue — load() would raise; discovery
    # must not be handed unreadable files by generate. Empty / non-list YAML:
    empty_doc = "playbooks/rhbk/empty.yml"
    (repo / empty_doc).write_text("{}\n", encoding="utf-8")
    catalogue.append({"dest": empty_doc, "app": "rhbk"})

    plan = local_components.build(repo, catalogue, _CONTROLLER, "dev")
    playbooks = [step["playbook"] for step in plan["steps"]]
    assert playbooks.count(orch_dest) == 1
    assert child_hosts in playbooks
    assert short_import in playbooks
    assert task_file not in playbooks
    assert empty_doc not in playbooks
    # Real parent uses FQCN keys only — confirm seed still does.
    orch_docs = yaml.safe_load((repo / orch_dest).read_text(encoding="utf-8"))
    assert all(
        "ansible.builtin.import_playbook" in doc for doc in orch_docs
    )
    assert all("import_playbook" not in doc for doc in orch_docs)


def test_build_includes_grafana_fqcn_orchestrator(tmp_path: Path) -> None:
    """Grafana parent uses ansible.builtin.import_playbook; discovery must keep it."""
    repo = tmp_path / "repo"
    grafana_dir = repo / "playbooks" / "grafana"
    grafana_dir.mkdir(parents=True)
    orch_src = (
        ROOT
        / "roles/bootstrap_generate_playbook_repo/files/playbooks/grafana"
        / "ado-grafana-orchestrate-bootstrap.yml"
    )
    orch_dest = "playbooks/grafana/ado-grafana-orchestrate-bootstrap.yml"
    (repo / orch_dest).write_text(orch_src.read_text(encoding="utf-8"), encoding="utf-8")
    child_hosts = "playbooks/grafana/ado-deploy-install-bootstrap.yml"
    (repo / child_hosts).write_text(
        (
            ROOT
            / "roles/bootstrap_generate_playbook_repo/files/playbooks/grafana"
            / "ado-deploy-install-bootstrap.yml"
        ).read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    catalogue = [
        {"dest": orch_dest, "app": "grafana_orchestrate"},
        {"dest": child_hosts, "app": "grafana"},
    ]
    plan = local_components.build(repo, catalogue, _CONTROLLER, "dev")
    playbooks = [step["playbook"] for step in plan["steps"]]
    assert playbooks.count(orch_dest) == 1
    assert child_hosts in playbooks
    orch_docs = yaml.safe_load((repo / orch_dest).read_text(encoding="utf-8"))
    assert any("hosts" in doc for doc in orch_docs)
    assert any("ansible.builtin.import_playbook" in doc for doc in orch_docs)
    orch_step = next(step for step in plan["steps"] if step["playbook"] == orch_dest)
    assert orch_step.get("title") == "Grafana"
    assert "Step 4" in (orch_step.get("reason") or "")
    install_step = next(step for step in plan["steps"] if step["playbook"] == child_hosts)
    assert install_step.get("title") == "Install Grafana"


def test_build_omits_legacy_grafana_fullstack_from_preflight_plan(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    grafana_dir = repo / "playbooks" / "grafana"
    grafana_dir.mkdir(parents=True)
    src_dir = (
        ROOT
        / "roles/bootstrap_generate_playbook_repo/files/playbooks/grafana"
    )
    orch_dest = "playbooks/grafana/ado-grafana-orchestrate-bootstrap.yml"
    install_dest = "playbooks/grafana/ado-deploy-install-bootstrap.yml"
    legacy_dest = "playbooks/grafana/ado-deploy-bootstrap.yml"
    for dest in (orch_dest, install_dest, legacy_dest):
        (repo / dest).write_text(
            (src_dir / Path(dest).name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    catalogue = [
        {"dest": orch_dest, "app": "grafana_orchestrate"},
        {"dest": install_dest, "app": "grafana"},
        {"dest": legacy_dest, "app": "grafana"},
    ]
    plan = local_components.build(repo, catalogue, _CONTROLLER, "dev")
    playbooks = [step["playbook"] for step in plan["steps"]]
    assert orch_dest in playbooks
    assert install_dest in playbooks
    assert legacy_dest not in playbooks
    titles = " ".join(str(step.get("title") or "") for step in plan["steps"])
    reasons = " ".join(str(step.get("reason") or "") for step in plan["steps"])
    assert "legacy" not in titles.lower()
    assert "orchestrat" not in titles.lower()
    assert "legacy" not in reasons.lower()
    assert "orchestrat" not in reasons.lower()


def test_build_malformed_yaml_raises_safely(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "playbooks").mkdir(parents=True)
    bad = "playbooks/bad.yml"
    (repo / bad).write_text(":\n  - {{\n", encoding="utf-8")
    raised = False
    try:
        local_components.build(
            repo,
            [{"dest": bad, "app": "x"}],
            _CONTROLLER,
            "dev",
        )
    except Exception:  # noqa: BLE001 — yaml lib raises variously
        raised = True
    assert raised, "malformed YAML must not silently become a plan step"
