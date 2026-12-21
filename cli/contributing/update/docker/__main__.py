#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from utils.cache.files import repository_files
from utils.update import rolling
from utils.update.docker import (
    apply_updates,
    find_outdated_compose_updates,
    find_outdated_updates,
)

from . import PROJECT_ROOT


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Update semver-based Docker image versions in roles/*/meta/services.yml."
    )
    parser.add_argument(
        "--compose",
        action="store_true",
        help=(
            "Update the image tags of the tracked YAML files holding a compose "
            "'services' mapping instead"
        ),
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=PROJECT_ROOT,
        help="Repository root to scan and update",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned updates without modifying files",
    )
    rolling.add_pins_argument(parser)
    args = parser.parse_args()

    repo_root = args.repo_root.resolve()
    if args.compose and repo_root != PROJECT_ROOT:
        parser.error(
            "--compose lists the tracked files of this checkout only; "
            "drop --repo-root or run the command from the other checkout"
        )
    updates = (
        find_outdated_compose_updates(repo_root, repository_files(), args.pins)
        if args.compose
        else find_outdated_updates(repo_root, args.pins)
    )

    if not updates:
        print("Docker image versions are already up to date.")
        return 0

    print("Planned Docker image updates:")
    for update in updates:
        rel_path = update.entry.config_path.relative_to(repo_root)
        print(
            f"- {rel_path}:{update.entry.service} "
            f"{update.entry.image} {update.entry.version} -> {update.latest}"
        )

    if args.dry_run:
        return 0

    changed_paths = apply_updates(updates)
    if changed_paths:
        print("\nUpdated files:")
        for path in changed_paths:
            print(f"- {path.relative_to(repo_root)}")
    else:
        print("\nNo files changed.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
