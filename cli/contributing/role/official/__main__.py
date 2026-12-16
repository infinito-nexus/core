from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
import time
from pathlib import Path

from cli.contributing.role.official.registry import (
    bump,
    failed_reverify,
    incompatible,
    listed,
    open_issue,
    write_entry,
)
from utils.github.app import (
    CLIENT_ID,
    PRIVATE_KEY,
    TIMEOUT,
    repository_rest,
    roles_app,
)
from utils.github.rest import Rest
from utils.roles.custom import MANIFEST_FILE, RELEASE_TAG
from utils.update.repository import git_ls_remote_tag_commits, latest_release

READ_ENV = "GITHUB_TOKEN"


def core_release_tags(repo_root: Path) -> dict[str, str]:
    """
    Args:
        repo_root: a core checkout with its tags fetched.

    Returns:
        Every release tag ``vX.Y.Z`` with the commit it peels to.
    """
    listing = subprocess.run(
        [
            "git",
            "for-each-ref",
            "--format=%(refname:short) %(objectname) %(*objectname)",
            "refs/tags",
        ],
        cwd=repo_root,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout
    tags: dict[str, str] = {}
    for line in listing.splitlines():
        tag, commit, *peeled = line.split()
        if tag.startswith("v") and RELEASE_TAG.fullmatch(tag):
            tags[tag] = peeled[0] if peeled else commit
    return tags


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cli contributing role official",
        description=(
            f"Keep the official roles of {MANIFEST_FILE} current: move an entry "
            "to a newer release tag of its repository only with a green verify "
            "run that passes the submission checks, rewriting its core pin and "
            "verified run; mark an entry incompatible and open an issue in its "
            "repository when its verify on the newest core release is red."
        ),
    )
    parser.add_argument(
        "--repo-root", required=True, type=Path, help="the core checkout to update"
    )
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()
    registry = repo_root / MANIFEST_FILE
    rest = Rest(token=os.environ[READ_ENV], timeout=TIMEOUT)
    core_tags = core_release_tags(repo_root)
    latest = latest_release(list(core_tags))
    today = dt.datetime.now(dt.UTC).date().isoformat()
    for item in listed(repo_root):
        tags = git_ls_remote_tag_commits(item.entry["url"])
        entry = bump(rest, item, tags, core_tags, today)
        if entry is not None:
            write_entry(registry, item.role, entry)
            print(f"{item.role}: {item.entry['version']} -> {entry['version']}")
            continue
        run = (
            None
            if latest is None
            else failed_reverify(rest, item, latest, core_tags[latest])
        )
        if run is None:
            continue
        write_entry(registry, item.role, incompatible(item.entry))
        print(f"{item.role}: incompatible with core {latest} ({run['html_url']})")
        app = roles_app(os.environ, int(time.time()))
        if app is None:
            print(f"{CLIENT_ID} and {PRIVATE_KEY} must be set", file=sys.stderr)
            return 1
        open_issue(repository_rest(app, item.slug), item.slug, latest, run["html_url"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
