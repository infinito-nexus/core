"""
Seed the affected resolver with the official roles a manifest change touches.

Usage:
  python -m cli.meta.roles.applications.resolution.official --base REV [--head REV]

Output:
  Whitespace-separated, sorted names (single line) of every role whose
  ``meta/official_roles.yml`` entry HEAD adds or changes against REV. The
  name is the manifest key, which is also the ``roles/<name>`` directory the
  pull places the role at, so it seeds
  :mod:`cli.meta.roles.applications.resolution.affected` as is.

Exit codes:
  0  Success; an empty line when no entry was added or changed.
  1  A manifest revision is no YAML mapping of role name to entry; callers
     MUST fall back to a full deploy.
  2  An entry was removed. Callers MUST fall back to a full deploy, as for a
     deleted in-tree role, because the resolver cannot enumerate the
     consumers of a role that is no longer placed.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Mapping

from yaml import YAMLError

from utils.cache.yaml import load_yaml_str
from utils.roles.custom import MANIFEST_FILE

EXIT_INVALID_MANIFEST = 1
EXIT_REMOVED_ENTRY = 2


def parse_registry(text: str) -> dict[str, object]:
    """
    Args:
        text: one revision of the manifest; empty when the revision has none.

    Returns:
        The entries keyed by role name.

    Raises:
        ValueError: *text* is no YAML.
        TypeError: *text* is YAML but no mapping.
    """
    try:
        data = load_yaml_str(text) if text.strip() else {}
    except YAMLError as exc:
        raise ValueError(f"{MANIFEST_FILE}: cannot parse ({exc})") from exc
    if data is None:
        return {}
    if not isinstance(data, Mapping):
        raise TypeError(f"{MANIFEST_FILE} must map a role name to its entry")
    return {str(role): entry for role, entry in data.items()}


def changed_entries(
    base: Mapping[str, object], head: Mapping[str, object]
) -> tuple[list[str], list[str]]:
    """
    Args:
        base: the manifest entries of the base revision, by role.
        head: the manifest entries of the head revision, by role.

    Returns:
        ``(changed, removed)``: the roles whose entry *head* adds or changes,
        and the roles *head* no longer lists, each sorted.
    """
    changed = sorted(role for role, entry in head.items() if base.get(role) != entry)
    removed = sorted(role for role in base if role not in head)
    return changed, removed


def _manifest_at(revision: str) -> str:
    result = subprocess.run(
        ["git", "show", f"{revision}:{MANIFEST_FILE}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout if result.returncode == 0 else ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            f"Print the roles whose {MANIFEST_FILE} entry HEAD adds or changes "
            "against a base revision."
        )
    )
    parser.add_argument("--base", required=True, help="Base revision of the diff.")
    parser.add_argument("--head", default="HEAD", help="Head revision of the diff.")
    args = parser.parse_args(argv)
    try:
        base = parse_registry(_manifest_at(args.base))
        head = parse_registry(_manifest_at(args.head))
    except (ValueError, TypeError) as exc:
        print(exc, file=sys.stderr)
        return EXIT_INVALID_MANIFEST
    changed, removed = changed_entries(base, head)
    if removed:
        print(
            f"removed official role(s) {removed}; caller must fall back to full deploy",
            file=sys.stderr,
        )
        return EXIT_REMOVED_ENTRY
    print(" ".join(changed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
