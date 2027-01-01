#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from utils.update.fetch import document
from utils.update.runner import (
    IMAGES_README,
    LABEL_SUFFIXES,
    bump_file,
    bump_workflows,
    newest_ubuntu_label,
)

from . import PROJECT_ROOT

RUNNER_TABLE = Path("utils", "github", "variant", "pools.py")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Raise every Ubuntu runner label of the workflows and of the deploy "
            "matrix to the newest GA GitHub-hosted image of its architecture."
        )
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=PROJECT_ROOT,
        help="Repository root whose .github/workflows and runner table are updated",
    )
    args = parser.parse_args()

    readme = document(IMAGES_README)
    labels = {arch: newest_ubuntu_label(readme, arch) for arch in LABEL_SUFFIXES}
    unlisted = [arch for arch, label in labels.items() if label is None]
    if unlisted:
        print(f"No GA {' and '.join(unlisted)} Ubuntu label found in {IMAGES_README}.")
        return 1

    repo_root = args.repo_root.resolve()
    table = repo_root / RUNNER_TABLE
    changed: set[Path] = set()
    for label in labels.values():
        changed.update(bump_workflows(repo_root / ".github" / "workflows", label))
        if bump_file(table, label):
            changed.add(table)
    newest = " and ".join(labels.values())
    if not changed:
        print(f"Every job already runs on {newest} or newer.")
        return 0

    print(f"Raised the runner labels to {newest} in:")
    for path in sorted(changed):
        print(f"- {path.relative_to(repo_root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
