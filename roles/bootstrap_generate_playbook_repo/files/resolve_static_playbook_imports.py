#!/usr/bin/env python3
"""Resolve static Ansible import/include targets for generated playbook seeds.

Ansible loads ``import_playbook`` / ``import_tasks`` / ``include_tasks`` at
parse time. Conditional ``when:`` on an import does **not** skip the need for
the target file to exist. Generation therefore must seed every relative static
dependency of an emitted playbook onto disk.

Disk presence is not execution authorization. Callers mark dependency-only
catalog rows separately from selection-driven plan entries.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

IMPORT_PLAYBOOK_KEYS = (
    "import_playbook",
    "ansible.builtin.import_playbook",
)
IMPORT_TASK_KEYS = (
    "import_tasks",
    "ansible.builtin.import_tasks",
    "include_tasks",
    "ansible.builtin.include_tasks",
)


def _is_relative_seed_target(target: str) -> bool:
    """True for same-tree relative YAML paths; false for FQCN / abs / URLs."""
    if not target or not isinstance(target, str):
        return False
    value = target.strip()
    if not value or value.startswith("/") or "://" in value:
        return False
    # Collection FQCN playbooks (infra.foo.bar) — not local seed files.
    if "/" not in value and value.count(".") >= 2:
        return False
    return value.endswith((".yml", ".yaml"))


def _walk(node, keys):
    if isinstance(node, dict):
        for key in keys:
            if key in node and isinstance(node[key], str):
                yield node[key]
        for value in node.values():
            yield from _walk(value, keys)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item, keys)


def static_targets_in_file(path: Path) -> set[str]:
    """Return relative import/include targets referenced by *path*."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return set()
    targets = set()
    for raw in _walk(data, IMPORT_PLAYBOOK_KEYS + IMPORT_TASK_KEYS):
        if _is_relative_seed_target(raw):
            targets.add(raw.strip())
    return targets


def resolve_closure(entry_paths: list[Path], seeds_root: Path) -> set[Path]:
    """BFS closure of relative static imports starting from *entry_paths*."""
    pending = [p.resolve() for p in entry_paths if p.is_file()]
    seen: set[Path] = set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        for target in static_targets_in_file(current):
            candidate = (current.parent / target).resolve()
            if not candidate.is_file():
                # Also try under seeds_root using the relative path from playbooks/
                rel = target
                alt = (seeds_root / rel).resolve()
                if alt.is_file():
                    candidate = alt
                else:
                    continue
            if candidate not in seen:
                pending.append(candidate)
    return seen


def catalog_by_src(catalog: list[dict]) -> dict[str, dict]:
    return {str(item.get("src") or ""): item for item in catalog if item.get("src")}


def catalog_by_dest(catalog: list[dict]) -> dict[str, dict]:
    return {str(item.get("dest") or ""): item for item in catalog if item.get("dest")}


def seed_path_for_catalog_item(item: dict, seeds_root: Path) -> Path:
    return seeds_root / str(item["src"])


def dest_for_seed_file(seed_file: Path, seeds_root: Path, catalog: list[dict]) -> str | None:
    """Map a resolved seed file path back to a catalog dest, if known."""
    try:
        rel = seed_file.resolve().relative_to(seeds_root.resolve())
    except ValueError:
        return None
    src = str(rel).replace("\\", "/")
    by_src = catalog_by_src(catalog)
    if src in by_src:
        return by_src[src]["dest"]
    # Fallback: match basename under the same component folder.
    by_dest = catalog_by_dest(catalog)
    for dest, item in by_dest.items():
        if Path(dest).name == seed_file.name and Path(item["src"]).name == seed_file.name:
            return dest
    return None


def expand_selected_with_parse_deps(
    selected: list[dict],
    full_catalog: list[dict],
    seeds_root: Path,
) -> list[dict]:
    """Return selected rows plus parse-only dependency rows from *full_catalog*.

    Dependency-only rows are copies of catalog entries with
    ``parse_dependency: true``. Already-selected dests are left unchanged.
    """
    selected_dests = {item["dest"] for item in selected}
    # Ansible rejectattr requires the attribute on every row; authorize
    # selection-driven rows explicitly (false) vs parse-only (true).
    authorized: list[dict] = []
    for item in selected:
        row = dict(item)
        row["parse_dependency"] = bool(row.get("parse_dependency", False))
        authorized.append(row)
    entry_files = [
        seed_path_for_catalog_item(item, seeds_root)
        for item in authorized
        if item.get("src")
    ]
    closure = resolve_closure(entry_files, seeds_root)
    by_dest = catalog_by_dest(full_catalog)
    extras: list[dict] = []
    seen_extra = set()
    for seed_file in sorted(closure):
        dest = dest_for_seed_file(seed_file, seeds_root, full_catalog)
        if not dest or dest in selected_dests or dest in seen_extra:
            continue
        if dest not in by_dest:
            continue
        row = dict(by_dest[dest])
        row["parse_dependency"] = True
        extras.append(row)
        seen_extra.add(dest)
    return authorized + extras


def validate_generated_import_graph(repo_playbooks: Path, parents: list[Path]) -> list[str]:
    """Return human-readable errors for missing static import targets under repo."""
    errors: list[str] = []
    for parent in parents:
        if not parent.is_file():
            errors.append(f"missing parent playbook: {parent}")
            continue
        pending = [parent.resolve()]
        seen: set[Path] = set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            for target in static_targets_in_file(current):
                candidate = (current.parent / target).resolve()
                if not candidate.is_file():
                    errors.append(
                        f"{current.relative_to(repo_playbooks.parent)} "
                        f"imports missing {target}"
                    )
                    continue
                # Stay inside generated playbooks tree.
                try:
                    candidate.relative_to(repo_playbooks.resolve())
                except ValueError:
                    continue
                pending.append(candidate)
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    expand = sub.add_parser(
        "expand",
        help="Expand selected catalog JSON with parse-only static dependencies",
    )
    expand.add_argument("--selected", required=True, type=Path)
    expand.add_argument("--catalog", required=True, type=Path)
    expand.add_argument("--seeds-root", required=True, type=Path)
    expand.add_argument("--output", type=Path)

    validate = sub.add_parser(
        "validate",
        help="Validate static import graph under a generated playbooks tree",
    )
    validate.add_argument("--repo", required=True, type=Path)
    validate.add_argument(
        "--parent",
        action="append",
        default=[],
        help="Parent playbook path relative to repo root (repeatable)",
    )

    args = parser.parse_args(argv)

    if args.cmd == "expand":
        selected = json.loads(args.selected.read_text(encoding="utf-8"))
        catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
        if not isinstance(selected, list) or not isinstance(catalog, list):
            print("selected and catalog must be JSON lists", file=sys.stderr)
            return 2
        expanded = expand_selected_with_parse_deps(
            selected, catalog, args.seeds_root
        )
        text = json.dumps(expanded, indent=2) + "\n"
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0

    if args.cmd == "validate":
        repo = args.repo
        playbooks = repo / "playbooks"
        parents = [
            (repo / rel).resolve()
            for rel in (args.parent or [])
        ]
        if not parents:
            # Default: any *orchestrate* parent under playbooks/
            parents = sorted(playbooks.rglob("*orchestrate*.yml")) if playbooks.is_dir() else []
        errors = validate_generated_import_graph(playbooks, parents)
        if errors:
            for err in errors:
                print(err, file=sys.stderr)
            return 1
        print("ok")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
