#!/usr/bin/env python3
"""Fail if raw ``#`` comments appear inside Jinja ``{{ }}`` in generate-env tasks.

Usage (from ado collection root):
  python3 scripts/check-jinja-folded-comments.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "roles/bootstrap_generate_env_vars/tasks"


def find_hash_comments_inside_jinja(text: str) -> list[tuple[int, str]]:
    """Return (line_number, line) for whole-line ``#`` comments inside ``{{ }}``."""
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


def main() -> int:
    offenders: list[str] = []
    for path in sorted(TASKS.glob("*.yml")):
        for line_no, line in find_hash_comments_inside_jinja(
            path.read_text(encoding="utf-8")
        ):
            offenders.append(f"{path.relative_to(ROOT)}:{line_no}: {line.strip()}")
    if offenders:
        print(
            "FAIL: raw # inside Jinja {{ }} "
            "(move notes outside the folded scalar; {# #} is also invalid inside {{ }})",
            file=sys.stderr,
        )
        print("\n".join(offenders), file=sys.stderr)
        return 1
    print("OK: no raw # comments inside Jinja in bootstrap_generate_env_vars/tasks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
