from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from cli.meta.roles.applications.new_in_branch import (
    declares_application_id,
    new_application_roles,
)

PRIORITY_CAP = 20


def seed_roles(changed_paths: list[str], roles_dir: Path) -> set[str]:
    """
    Args:
        changed_paths: repository-relative paths changed by the diff.
        roles_dir: the ``roles/`` directory of the checkout.

    Returns:
        roles a path seeds: ``roles/<role>/...`` and ``tests/**/roles/<role>/...``
        where ``roles/<role>`` exists; other paths seed nothing.
    """
    seeds: set[str] = set()
    for path in changed_paths:
        parts = path.split("/")
        if parts[0] == "roles" and len(parts) > 2:
            role = parts[1]
        elif parts[0] == "tests" and "roles" in parts[1:-1]:
            role = parts[parts.index("roles", 1) + 1]
            if role == parts[-1]:
                continue
        else:
            continue
        if role and (roles_dir / role).is_dir():
            seeds.add(role)
    return seeds


def priority_roles(
    changed_paths: list[str], new_roles: list[str], roles_dir: Path
) -> list[str]:
    """
    Args:
        changed_paths: repository-relative paths changed by the diff.
        new_roles: application roles new on the branch.
        roles_dir: the ``roles/`` directory of the checkout.

    Returns:
        sorted application roles that changed or are new; only the new roles
        when the union exceeds ``PRIORITY_CAP``.
    """
    changed_apps = {
        role
        for role in seed_roles(changed_paths, roles_dir)
        if declares_application_id(roles_dir / role)
    }
    union = changed_apps | set(new_roles)
    if len(union) > PRIORITY_CAP:
        return sorted(new_roles)
    return sorted(union)


def changed_paths_against(ref: str) -> list[str] | None:
    """
    Args:
        ref: baseline ref the branch diverged from.

    Returns:
        paths changed since the merge base with ``ref``; ``None`` when git
        cannot resolve it.
    """
    try:
        base = subprocess.run(
            ["git", "merge-base", ref, "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        out = subprocess.run(
            ["git", "diff", "--name-only", base, "HEAD", "--"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return [line for line in out.stdout.splitlines() if line]


def main(argv: list[str]) -> int:
    """
    Args:
        argv: ``[ref]``, the baseline ref such as ``origin/main``.

    Returns:
        exit code; the priority line goes to stdout, empty when the baseline
        is unavailable.
    """
    if len(argv) != 1:
        print("usage: priority_roles <ref>", file=sys.stderr)
        return 2
    ref = argv[0]
    paths = changed_paths_against(ref)
    if paths is None:
        print()
        return 0
    roles_dir = Path("roles")
    print(
        " ".join(
            priority_roles(paths, new_application_roles(roles_dir, ref), roles_dir)
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
