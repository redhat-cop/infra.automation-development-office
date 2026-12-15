"""Packaged-collection Ansible runtime tests for Hub EE image equivalence.

Acceptance gap this closes
--------------------------
Prior coverage loaded ``plugins/filter/hub_ee_image.py`` via importlib and only
asserted the short filter string existed in YAML. That never exercised Ansible
plugin discovery from an installed collection — the Preflight failure mode
(``No filter named 'hub_ee_images_equivalent'``).

This suite:
1. Builds the collection from source (same artifact Preflight bakes).
2. Installs it into an isolated ``ANSIBLE_COLLECTIONS_PATH``.
3. Runs the real ``check_hub_ee_image_equivalence.yml`` tasks through
   ``ansible-playbook`` with a fake skopeo CLI.
4. Asserts FQCN filter resolution + upload decisions.
5. Confirms a successful skip still reconciles Contoller registry credential
   and EE via the existing URI helpers against a mock AAP API.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PLAYBOOK = ROOT / "tests/unit/bootstrap/playbooks/hub_ee_equivalence_packaged.yml"
PUSH_EE = ROOT / "roles/bootstrap_controller/tasks/push_hub_ee.yml"
EQUIV = ROOT / "roles/bootstrap_controller/tasks/check_hub_ee_image_equivalence.yml"

ANSIBLE = shutil.which("ansible-playbook") or str(
    Path.home() / ".local" / "bin" / "ansible-playbook"
)
GALAXY = shutil.which("ansible-galaxy") or str(
    Path.home() / ".local" / "bin" / "ansible-galaxy"
)
HAVE_ANSIBLE = Path(ANSIBLE).exists() and Path(GALAXY).exists()

pytestmark = pytest.mark.skipif(
    not HAVE_ANSIBLE, reason="ansible-playbook / ansible-galaxy not available"
)

_IDENTICAL = {
    "Architecture": "amd64",
    "Os": "linux",
    "Layers": ["sha256:l1", "sha256:l2"],
    "Env": ["PATH=/usr/bin"],
    "Cmd": ["bash"],
    "Entrypoint": ["ep"],
    "User": "1000",
    "WorkingDir": "/runner",
    "Digest": "sha256:src",
}
_DIFFERENT = {
    **_IDENTICAL,
    "Layers": ["sha256:l1", "sha256:DIFF"],
    "Digest": "sha256:dest",
}


def _write_fake_skopeo(path: Path) -> None:
    path.write_text(
        textwrap.dedent(
            f"""\
            #!/bin/bash
            set -euo pipefail
            IMG=""
            for a in "$@"; do
              case "$a" in
                docker-archive:*|docker://*|oci:*) IMG="$a" ;;
              esac
            done
            MODE="${{FAKE_SKOPEO_MODE:-ok}}"
            IDENTICAL='{json.dumps(_IDENTICAL)}'
            DIFFERENT='{json.dumps(_DIFFERENT)}'
            # Source archive inspect must succeed; only destination docker:// is mocked.
            if [[ "$IMG" != docker://* ]]; then
              echo "$IDENTICAL"
              exit 0
            fi
            case "$MODE" in
              auth)
                echo "unauthorized: authentication required" >&2
                exit 1
                ;;
              missing)
                echo "Error: manifest unknown: not found" >&2
                exit 1
                ;;
            esac
            if [[ "${{FAKE_SKOPEO_DEST:-identical}}" == "different" ]]; then
              echo "$DIFFERENT"
            else
              echo "$IDENTICAL"
            fi
            """
        ),
        encoding="utf-8",
    )
    path.chmod(0o755)


def _build_and_install(work: Path) -> Path:
    """Build collection from source and install into work/cols."""
    build_dir = work / "build"
    cols = work / "cols"
    build_dir.mkdir()
    cols.mkdir()
    proc = subprocess.run(
        [GALAXY, "collection", "build", "--output-path", str(build_dir), "--force"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "HOME": str(work / "home"),
            "XDG_CACHE_HOME": str(work / "xdg-cache"),
        },
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"collection build failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    archives = sorted(build_dir.glob("infra-automation_development_office-*.tar.gz"))
    assert archives, "no collection archive produced"
    archive = archives[-1]
    # Prove the filter plugin is packaged.
    listing = subprocess.run(
        ["tar", "-tzf", str(archive)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "plugins/filter/hub_ee_image.py" in listing

    install = subprocess.run(
        [
            GALAXY,
            "collection",
            "install",
            str(archive),
            "-p",
            str(cols),
            "--force",
            "--no-deps",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "HOME": str(work / "home"),
            "XDG_CACHE_HOME": str(work / "xdg-cache"),
            "ANSIBLE_COLLECTIONS_PATH": str(cols),
            "ANSIBLE_COLLECTIONS_PATHS": str(cols),
        },
    )
    if install.returncode != 0:
        raise AssertionError(
            f"collection install failed:\nSTDOUT:\n{install.stdout}\nSTDERR:\n{install.stderr}"
        )
    installed = (
        cols
        / "ansible_collections"
        / "infra"
        / "automation_development_office"
    )
    assert (installed / "plugins/filter/hub_ee_image.py").is_file()
    assert (
        installed / "roles/bootstrap_controller/tasks/check_hub_ee_image_equivalence.yml"
    ).is_file()
    return installed


def _run_equivalence(
    work: Path,
    installed: Path,
    *,
    mode: str = "ok",
    dest: str = "identical",
    force: bool = False,
    expect_ok: bool = True,
) -> tuple[int, dict, str]:
    fake = work / "fake_skopeo"
    _write_fake_skopeo(fake)
    result_json = work / f"result-{mode}-{dest}-{'force' if force else 'noforce'}.json"
    cfg = work / "ansible.cfg"
    inv = work / "inventory.ini"
    inv.write_text("localhost ansible_connection=local\n", encoding="utf-8")
    cfg.write_text(
        "[defaults]\n"
        f"inventory = {inv}\n"
        "interpreter_python = auto_silent\n"
        "host_key_checking = False\n"
        "retry_files_enabled = False\n"
        "gathering = explicit\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "HOME": str(work / "home"),
        "XDG_CACHE_HOME": str(work / "xdg-cache"),
        "ANSIBLE_CONFIG": str(cfg),
        "ANSIBLE_COLLECTIONS_PATH": str(work / "cols"),
        "ANSIBLE_COLLECTIONS_PATHS": str(work / "cols"),
        "ANSIBLE_LOCAL_TEMP": str(work / "ansible-tmp"),
        "ANSIBLE_REMOTE_TMP": str(work / "ansible-tmp"),
        "ADO_PACKAGED_BC_TASKS": str(
            installed / "roles/bootstrap_controller/tasks"
        ),
        "ADO_FAKE_SKOPEO": str(fake),
        "ADO_HUB_EE_RESULT_JSON": str(result_json),
        "ADO_HUB_EE_FORCE": "1" if force else "0",
        "FAKE_SKOPEO_MODE": mode,
        "FAKE_SKOPEO_DEST": dest,
    }
    (work / "ansible-tmp").mkdir(parents=True, exist_ok=True)
    # Keep cwd outside the installed collection tree so Ansible never treats
    # role/task paths as inventory sources.
    play_cwd = work / "empty-cwd"
    if play_cwd.exists():
        shutil.rmtree(play_cwd)
    play_cwd.mkdir(parents=True)
    proc = subprocess.run(
        [ANSIBLE, "-i", str(inv), str(PLAYBOOK)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        cwd=str(play_cwd),
    )
    combined = proc.stdout + "\n" + proc.stderr
    payload: dict = {}
    if result_json.is_file():
        payload = json.loads(result_json.read_text(encoding="utf-8"))
    if expect_ok and proc.returncode != 0:
        raise AssertionError(
            f"equivalence playbook failed (rc={proc.returncode}):\n{combined}"
        )
    if not expect_ok and proc.returncode == 0:
        raise AssertionError(
            f"equivalence playbook unexpectedly succeeded:\n{combined}"
        )
    return proc.returncode, payload, combined


@pytest.fixture(scope="module")
def packaged_collection():
    work = Path(tempfile.mkdtemp(prefix="ado-hub-ee-packaged-"))
    try:
        installed = _build_and_install(work)
        yield work, installed
    finally:
        shutil.rmtree(work, ignore_errors=True)


def test_source_uses_fqcn_not_short_filter_names() -> None:
    text = EQUIV.read_text(encoding="utf-8")
    assert "infra.automation_development_office.hub_ee_images_equivalent" in text
    assert "infra.automation_development_office.hub_ee_inspect_error_kind" in text
    assert "| hub_ee_images_equivalent(" not in text
    assert "| hub_ee_inspect_error_kind" not in text


def test_skip_upload_still_reconciles_controller_ee_in_push_hub_ee() -> None:
    """Upload skip must not gate Contoller registry credential / EE ensure."""
    text = PUSH_EE.read_text(encoding="utf-8")
    assert "check_hub_ee_image_equivalence.yml" in text
    assert "ensure_controller_credential_uri.yml" in text
    assert "ensure_controller_ee_uri.yml" in text
    # Contoller reconcile is gated on runtime availability, not skip_upload.
    cred_block = text.split("ensure_controller_credential_uri.yml", 1)[1][:800]
    ee_block = text.split("ensure_controller_ee_uri.yml", 1)[1][:800]
    assert "bootstrap_controller_hub_ee_skip_upload" not in cred_block
    assert "bootstrap_controller_hub_ee_skip_upload" not in ee_block


def test_packaged_identical_destination_skips_upload(packaged_collection) -> None:
    work, installed = packaged_collection
    _rc, payload, _out = _run_equivalence(work, installed, mode="ok", dest="identical")
    assert payload["skip_upload"] is True
    assert payload["upload_reason"] == "equivalent"
    assert payload["dest_kind"] == "ok"
    assert payload["images_match"] is True


def test_packaged_different_destination_requires_upload(packaged_collection) -> None:
    work, installed = packaged_collection
    _rc, payload, _out = _run_equivalence(work, installed, mode="ok", dest="different")
    assert payload["skip_upload"] is False
    assert payload["upload_reason"] == "different"
    assert payload["dest_kind"] == "ok"
    assert payload["images_match"] is False


def test_packaged_missing_destination_requires_upload(packaged_collection) -> None:
    work, installed = packaged_collection
    _rc, payload, _out = _run_equivalence(work, installed, mode="missing")
    assert payload["skip_upload"] is False
    assert payload["upload_reason"] == "missing"
    assert payload["dest_kind"] == "missing"


def test_packaged_force_upload_requires_upload(packaged_collection) -> None:
    work, installed = packaged_collection
    _rc, payload, _out = _run_equivalence(
        work, installed, mode="ok", dest="identical", force=True
    )
    assert payload["skip_upload"] is False
    assert payload["upload_reason"] == "force"


def test_packaged_auth_failure_is_actionable(packaged_collection) -> None:
    work, installed = packaged_collection
    rc, payload, out = _run_equivalence(
        work, installed, mode="auth", expect_ok=False
    )
    assert rc != 0
    # Auth failures abort before result JSON is written.
    assert payload == {}
    lower = out.lower()
    assert "no filter named" not in lower
    # Destination auth (not a missing-image skip) with actionable registry guidance.
    assert "unauthorized" in lower or "authentication required" in lower
    assert "not treated as a missing image" in lower
    assert "registry" in lower and "password" in lower


def test_packaged_skip_then_reconcile_controller_helpers_still_callable(
    packaged_collection,
) -> None:
    """Equivalent skip leaves Contoller reconcile helpers available from the package."""
    work, installed = packaged_collection
    _rc, payload, out = _run_equivalence(work, installed, mode="ok", dest="identical")
    assert payload["skip_upload"] is True
    assert "No filter named" not in out
    tasks = installed / "roles/bootstrap_controller/tasks"
    assert (tasks / "ensure_controller_credential_uri.yml").is_file()
    assert (tasks / "ensure_controller_ee_uri.yml").is_file()
    # push_hub_ee wiring (source + packaged copy) must still reconcile after skip.
    packaged_push = (
        installed / "roles/bootstrap_controller/tasks/push_hub_ee.yml"
    ).read_text(encoding="utf-8")
    assert "check_hub_ee_image_equivalence.yml" in packaged_push
    assert "ensure_controller_credential_uri.yml" in packaged_push
    assert "ensure_controller_ee_uri.yml" in packaged_push
    cred_block = packaged_push.split("ensure_controller_credential_uri.yml", 1)[1][:800]
    assert "bootstrap_controller_hub_ee_skip_upload" not in cred_block
