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
        roles a path seeds: ``roles/<role>/...`` where ``roles/<role>`` exists;
        other paths seed nothing.
    """
    seeds: set[str] = set()
    for path in changed_paths:
        parts = path.split("/")
        if parts[0] != "roles" or len(parts) < 3:
            continue
        role = parts[1]
        if role and (roles_dir / role).is_dir():
            seeds.add(role)
    return seeds


def priority_roles(
    changed_paths: list[str], new_roles: list[str], roles_dir: Path, listed: set[str]
) -> list[str]:
    """
    Args:
        changed_paths: repository-relative paths changed by the diff.
        new_roles: application roles new on the branch.
        roles_dir: the ``roles/`` directory of the checkout.
        listed: the only roles the run may deploy; empty when it may deploy
            every role.

    Returns:
        sorted application roles that changed or are new; only the new roles
        when the union exceeds ``PRIORITY_CAP``.
    """
    changed_apps = {
        role
        for role in seed_roles(changed_paths, roles_dir)
        if declares_application_id(roles_dir / role)
    }
    new = set(new_roles)
    if listed:
        new &= listed
        changed_apps &= listed
    union = changed_apps | new
    return sorted(new if len(union) > PRIORITY_CAP else union)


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
        argv: ``[ref, listed]``, the baseline ref such as ``origin/main`` and
            the space-separated roles the run may deploy, empty for every role.

    Returns:
        exit code; the priority line goes to stdout, with only the new roles
        when the branch shares no commit with the baseline.
    """
    if len(argv) != 2:
        print("usage: priority_roles <ref> <listed roles>", file=sys.stderr)
        return 2
    ref, listed = argv
    paths = changed_paths_against(ref)
    if paths is None:
        print(
            f"priority_roles: no diff against {ref}; only new roles lead",
            file=sys.stderr,
        )
        paths = []
    roles_dir = Path("roles")
    print(
        " ".join(
            priority_roles(
                paths,
                new_application_roles(roles_dir, ref),
                roles_dir,
                set(listed.split()),
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
