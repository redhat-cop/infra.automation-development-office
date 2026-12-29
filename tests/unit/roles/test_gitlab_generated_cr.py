"""ansible-playbook builds a CRD-valid GitLab custom resource from role helpers."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
ANSIBLE = shutil.which("ansible-playbook")
pytestmark = pytest.mark.skipif(not ANSIBLE, reason="ansible-playbook not installed")


def run_build(tmp_path: Path, ansible: str):
    collections = tmp_path / "collections"
    dest = collections / "ansible_collections/infra/automation_development_office"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.symlink_to(ROOT, target_is_directory=True)
    playbook = tmp_path / "build-cr.yml"
    playbook.write_text(
        """
- hosts: localhost
  gather_facts: false
  tasks:
    - ansible.builtin.set_fact:
        gitlab_cr: >-
          {{
            {
              'hostname': 'gitlab.apps.example.test',
              'chart_version': '10.7.0',
              'namespace': 'gitlab-system',
              'storage_class': 'ocs-storagecluster-ceph-rbd',
              'storage_size': '50Gi',
              'tls_mode': 'edge',
              'crd_spec_fields': ['chart'],
              'postgres_host': 'gitlab-postgresql',
              'redis_host': 'gitlab-redis',
              'redis_secret': 'gitlab-redis-secret'
            }
            | infra.automation_development_office.gitlab_build_cr
          }}
    - ansible.builtin.set_fact:
        gitlab_values_check: >-
          {{
            gitlab_cr.spec.chart['values']
            | infra.automation_development_office.gitlab_validate_chart_values('10.7.0')
          }}
    - ansible.builtin.assert:
        that:
          - gitlab_cr.spec.keys() | list == ['chart']
          - gitlab_values_check.ok | bool
          - gitlab_cr.spec.chart['values']['nginx-ingress'].enabled == false
    - ansible.builtin.debug:
        msg: "{{ gitlab_cr | to_json }}"
""",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env.update({
        "ANSIBLE_COLLECTIONS_PATH": str(collections),
        "ANSIBLE_LOCAL_TEMP": str(tmp_path / "ansible-local"),
        "ANSIBLE_RETRY_FILES_ENABLED": "0",
        "ANSIBLE_NOCOLOR": "1",
    })
    return subprocess.run(
        [ansible, "-i", "localhost,", "-c", "local", str(playbook)],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize(
    "ansible",
    [
        ANSIBLE,
        "/tmp/ado-ansible-216/bin/ansible-playbook",
        "/tmp/ado-ansible-2217/bin/ansible-playbook",
    ],
)
def test_generated_gitlab_cr_is_chart_only(tmp_path: Path, ansible: str):
    if not ansible or (ansible != ANSIBLE and not Path(ansible).exists()):
        pytest.skip(f"{ansible} is not installed")
    result = run_build(tmp_path, ansible)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "gitlab.apps.example.test" in result.stdout
    assert "10.7.0" in result.stdout
    assert "All assertions passed" in result.stdout
