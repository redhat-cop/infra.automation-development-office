"""Generated ACM and OpenShift Virtualization uninstalls for Using AAP and Without AAP.

Generation uses the local collection source. The generated playbooks then run
against the simulated cluster used by the component uninstall tests.
"""

from __future__ import annotations

import importlib.util
import shutil
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harness = _load("acs_generate_harness", HERE / "test_acs_operator_readiness_playbook.py")
uninstall = _load("acm_virt_uninstall", HERE.parent / "roles/test_acm_virt_uninstall_playbook.py")
cluster = uninstall.cluster
# With two extra runtimes, AAP uses the first and Without AAP uses the second.
RUNTIMES = dict(zip((True, False), uninstall.VERSIONS[1:]))

ENV = "acm_virt"
COMPONENTS = {uninstall.ACM: uninstall.installed_acm, uninstall.VIRT: uninstall.installed_virt}
pytestmark = pytest.mark.skipif(not harness.ANSIBLE, reason="ansible-playbook not installed")


@pytest.fixture
def work():
    # Generation refuses /tmp, so use a scratch directory in the user cache.
    base = Path.home() / ".cache" / "ado-acm-virt-generate-tests"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(dir=base))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def generate(work: Path, using_aap: bool) -> Path:
    preflight = harness._preflight(using_aap=using_aap)
    preflight["environment"] = ENV
    preflight["git"]["overrides"] = {"job_and_workflow_templates": True}
    preflight["component_apps"]["openshift"] = ["acm", "ocp_virtualization"]
    preflight["component_config"] = {}
    try:
        harness._run_generate(work, preflight)
    except AssertionError as error:
        # The shared harness expects the ACS playbook after a successful run.
        if "generated ACS playbook missing" not in str(error):
            raise
    repo = work / "repo"
    for playbook in COMPONENTS:
        seed = uninstall.SEEDS / playbook
        assert (repo / playbook).read_text() == seed.read_text(), playbook
    return repo


def run(work, cluster, repo, playbook, using_aap):
    code, out = uninstall.run_playbook(
        work,
        cluster,
        repo,
        playbook,
        extra={"env": ENV},
        ansible=RUNTIMES.get(using_aap, harness.ANSIBLE),
    )
    assert code == 0, out[-6000:]
    return out


@pytest.mark.parametrize("using_aap", [False, True])
def test_generated_uninstall(work, cluster, using_aap):
    repo = generate(work, using_aap)
    for playbook, install in COMPONENTS.items():
        install(cluster)
        run(work, cluster, repo, playbook, using_aap)
        assert not cluster.list("MultiClusterHub") and not cluster.list("HyperConverged")
        cluster.writes.clear()
        run(work, cluster, repo, playbook, using_aap)
        assert cluster.writes == []
        cluster.assert_unrelated_untouched()
    left = uninstall.leftovers(cluster)
    assert {k[0] for k in left} == {"CustomResourceDefinition"}
    assert not cluster.get("Namespace", uninstall.CNV)
    assert not cluster.get("Namespace", uninstall.HUB)
    assert not cluster.list("HyperConverged") and not cluster.list("MultiClusterHub")


@pytest.mark.parametrize("using_aap", [False, True])
def test_generated_uninstall_protects_virtual_machines(work, cluster, using_aap):
    repo = generate(work, using_aap)
    uninstall.installed_virt(cluster)
    cluster.put(uninstall.obj("VirtualMachine", "web", "apps"))
    code, out = uninstall.run_playbook(
        work,
        cluster,
        repo,
        uninstall.VIRT,
        extra={"env": ENV},
        ansible=RUNTIMES.get(using_aap, harness.ANSIBLE),
    )
    assert code != 0 and "VirtualMachine apps/web" in out
    assert cluster.writes == []
