"""Catch Python-style # comments inside Jinja {{ }} folded scalars.

A YAML ``#`` line indented inside a ``>-`` / ``|`` Jinja expression is *not*
a YAML comment — it becomes part of the template string. Ansible then fails at
runtime with ``Syntax error in template: unexpected char '#'``.

Jinja ``{# … #}`` is also invalid inside ``{{ }}`` expression context on
ansible-core 2.18. Documentation must live as YAML comments *outside* the
folded scalar.

This gate would have failed the RHBK selection-contract change that inserted
``# Missing rhbk options key…`` into ``bootstrap_generate_env_vars`` set_fact.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TASKS = ROOT / "roles/bootstrap_generate_env_vars/tasks"


def find_hash_comments_inside_jinja(text: str) -> list[tuple[int, str]]:
    """Return (line_number, line) for whole-line ``#`` comments inside ``{{ }}``.

    Only lines whose first non-whitespace character is ``#`` while Jinja depth
    is > 0 are flagged. YAML comments that merely *mention* ``{{`` in their
    text (outside an expression) are ignored.
    """
    hits: list[tuple[int, str]] = []
    depth = 0
    for i, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if depth == 0 and stripped.startswith("#"):
            continue
        if depth > 0 and stripped.startswith("#"):
            hits.append((i, line.rstrip()))
            continue
        depth += line.count("{{") - line.count("}}")
        if depth < 0:
            depth = 0
    return hits


def test_scanner_detects_defective_hash_inside_jinja() -> None:
    """Prove the gate fails on the exact defect class from the live regression."""
    defective = """
    bootstrap_generate_env_vars_components: >-
      {{
        (
          # Missing rhbk options key → legacy Install. Explicit [] → never Install.
          ['rhbk']
          if true
          else []
        )
      }}
    """
    hits = find_hash_comments_inside_jinja(defective)
    assert hits, "scanner must flag raw # inside Jinja"
    assert any("Missing rhbk" in comment for _line_number, comment in hits)


def test_scanner_ignores_yaml_comments_that_mention_jinja() -> None:
    text = """
# base DNs become "{{ vault_topology_... }}" references.
- name: example
  ansible.builtin.set_fact:
    x: "{{ 1 + 1 }}"
"""
    assert find_hash_comments_inside_jinja(text) == []


def test_scanner_allows_clean_expression() -> None:
    ok = """
    bootstrap_generate_env_vars_components: >-
      {{
        (
          ['rhbk']
          if true
          else []
        )
      }}
    """
    assert find_hash_comments_inside_jinja(ok) == []


def test_bootstrap_generate_env_vars_tasks_have_no_hash_in_jinja() -> None:
    offenders: list[str] = []
    for path in sorted(TASKS.glob("*.yml")):
        hits = find_hash_comments_inside_jinja(path.read_text(encoding="utf-8"))
        for line_no, line in hits:
            offenders.append(f"{path.relative_to(ROOT)}:{line_no}: {line.strip()}")
    assert not offenders, (
        "Raw # comments inside Jinja {{ }} break Ansible at runtime "
        "(unexpected char '#'). Move notes outside the folded scalar.\n"
        + "\n".join(offenders)
    )


@pytest.mark.skipif(
    not Path("/usr/bin/ansible-playbook").exists()
    and not Path.home().joinpath(".local/bin/ansible-playbook").exists(),
    reason="ansible-playbook not installed",
)
def test_ansible_rejects_hash_comment_and_accepts_clean_expression(tmp_path: Path) -> None:
    """Runtime proof: Ansible rejects ``#`` inside ``{{ }}``; clean expression works."""
    import os
    import shutil
    import subprocess

    ansible = shutil.which("ansible-playbook")
    assert ansible

    bad = tmp_path / "bad.yml"
    bad.write_text(
        """---
- hosts: localhost
  gather_facts: false
  connection: local
  tasks:
    - name: Defective hash comment inside Jinja
      ansible.builtin.set_fact:
        sample: >-
          {{
            (
              # bad python-style comment
              ['x']
              if true
              else []
            )
          }}
""",
        encoding="utf-8",
    )
    good = tmp_path / "good.yml"
    good.write_text(
        """---
- hosts: localhost
  gather_facts: false
  connection: local
  tasks:
    - name: Clean Jinja expression
      ansible.builtin.set_fact:
        sample: >-
          {{
            (
              ['x']
              if true
              else []
            )
          }}
""",
        encoding="utf-8",
    )

    env = {**os.environ, "ANSIBLE_LOCALHOST_WARNING": "False"}
    bad_run = subprocess.run(
        [ansible, str(bad)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert bad_run.returncode != 0, bad_run.stdout + bad_run.stderr
    assert "unexpected char '#'" in (bad_run.stdout + bad_run.stderr)

    good_run = subprocess.run(
        [ansible, str(good)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert good_run.returncode == 0, good_run.stdout + good_run.stderr
