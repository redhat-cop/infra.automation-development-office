"""Unit tests for Hub EE image equivalence filters."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins/filter/hub_ee_image.py"


def _load():
    spec = importlib.util.spec_from_file_location("hub_ee_image", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _base(**extra):
    doc = {
        "Digest": "sha256:aaaa",
        "Architecture": "amd64",
        "Os": "linux",
        "Layers": ["sha256:l1", "sha256:l2"],
        "Env": ["PATH=/usr/bin", "HOME=/home/runner"],
        "Cmd": ["ansible-runner", "run", "/runner"],
        "Entrypoint": ["entrypoint.sh"],
        "User": "1000",
        "WorkingDir": "/runner",
    }
    doc.update(extra)
    return doc


def test_equivalent_layers_arch_and_config_match() -> None:
    mod = _load()
    src = _base(Digest="sha256:aaaa")
    dest = _base(Digest="sha256:bbbb")  # archive vs registry digest may differ
    assert mod.hub_ee_images_equivalent(src, dest) is True


def test_identical_layers_different_env_not_equivalent() -> None:
    mod = _load()
    src = _base(Env=["PATH=/usr/bin", "FOO=1"])
    dest = _base(Env=["PATH=/usr/bin", "FOO=2"])
    assert mod.hub_ee_images_equivalent(src, dest) is False


def test_identical_layers_different_cmd_not_equivalent() -> None:
    mod = _load()
    src = _base(Cmd=["ansible-runner", "run", "/runner"])
    dest = _base(Cmd=["sleep", "infinity"])
    assert mod.hub_ee_images_equivalent(src, dest) is False


def test_identical_layers_different_entrypoint_not_equivalent() -> None:
    mod = _load()
    src = _base(Entrypoint=["entrypoint.sh"])
    dest = _base(Entrypoint=["other-entry.sh"])
    assert mod.hub_ee_images_equivalent(src, dest) is False


def test_identical_layers_different_user_not_equivalent() -> None:
    mod = _load()
    src = _base(User="1000")
    dest = _base(User="0")
    assert mod.hub_ee_images_equivalent(src, dest) is False


def test_config_present_on_one_side_only_not_equivalent() -> None:
    mod = _load()
    src = _base()
    dest = {
        "Architecture": "amd64",
        "Os": "linux",
        "Layers": ["sha256:l1", "sha256:l2"],
        # no Env/Cmd/Entrypoint/User — must not skip upload
    }
    assert mod.hub_ee_images_equivalent(src, dest) is False


def test_nested_config_block_compared() -> None:
    mod = _load()
    src = {
        "Architecture": "amd64",
        "Os": "linux",
        "Layers": ["sha256:l1"],
        "Config": {
            "Env": ["A=1"],
            "Cmd": ["run"],
            "Entrypoint": ["ep"],
            "User": "1000",
        },
    }
    dest = {
        "Architecture": "amd64",
        "Os": "linux",
        "Layers": ["sha256:l1"],
        "Env": ["A=1"],
        "Cmd": ["run"],
        "Entrypoint": ["ep"],
        "User": "1000",
    }
    assert mod.hub_ee_images_equivalent(src, dest) is True
    dest_diff = dict(dest)
    dest_diff["Env"] = ["A=2"]
    assert mod.hub_ee_images_equivalent(src, dest_diff) is False


def test_different_layers_not_equivalent() -> None:
    mod = _load()
    src = _base(Layers=["sha256:l1"])
    dest = _base(Layers=["sha256:l2"])
    assert mod.hub_ee_images_equivalent(src, dest) is False


def test_missing_layers_not_equivalent() -> None:
    mod = _load()
    assert mod.hub_ee_images_equivalent({"Architecture": "amd64"}, {"Layers": ["a"]}) is False
    assert mod.hub_ee_images_equivalent({"Layers": ["a"]}, {}) is False


def test_arch_mismatch_not_equivalent() -> None:
    mod = _load()
    src = _base(Architecture="amd64")
    dest = _base(Architecture="arm64")
    assert mod.hub_ee_images_equivalent(src, dest) is False


def test_digest_alone_never_decides() -> None:
    mod = _load()
    src = {"Digest": "sha256:same", "Layers": []}
    dest = {"Digest": "sha256:same", "Layers": []}
    assert mod.hub_ee_images_equivalent(src, dest) is False


def test_inspect_error_kind_auth_vs_missing() -> None:
    mod = _load()
    assert mod.hub_ee_inspect_error_kind("unauthorized: authentication required") == "auth"
    assert mod.hub_ee_inspect_error_kind("HTTP 401 from registry") == "auth"
    assert mod.hub_ee_inspect_error_kind("manifest unknown: Not Found") == "missing"
    assert mod.hub_ee_inspect_error_kind("name unknown: repo") == "missing"
    assert mod.hub_ee_inspect_error_kind("connection refused") == "other"


def test_json_string_inspect_docs() -> None:
    mod = _load()
    src = json_dumps(
        {
            "Architecture": "amd64",
            "Layers": ["sha256:a"],
            "Env": ["X=1"],
            "Cmd": ["c"],
            "User": "1",
        }
    )
    dest = json_dumps(
        {
            "Architecture": "amd64",
            "Layers": ["sha256:a"],
            "Digest": "sha256:x",
            "Env": ["X=1"],
            "Cmd": ["c"],
            "User": "1",
        }
    )
    assert mod.hub_ee_images_equivalent(src, dest) is True


def json_dumps(obj: dict) -> str:
    import json

    return json.dumps(obj)
