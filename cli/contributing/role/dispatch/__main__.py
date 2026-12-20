from __future__ import annotations

import argparse
import os
import sys
import time
from typing import TYPE_CHECKING

from utils.github.app import CLIENT_ID, PRIVATE_KEY, installed_repositories, roles_app
from utils.roles.custom import REPOSITORY_PREFIX

if TYPE_CHECKING:
    from collections.abc import Mapping

    from utils.github.rest import Rest

EVENT = "infinito-core-release"


def dispatch(repositories: Mapping[str, Rest], version: str, commit: str) -> list[str]:
    """
    Args:
        repositories: every repository that installed the App, with a
            client of its installation.
        version: the core release tag.
        commit: the commit of that tag.

    Returns:
        The ``i8-role-*`` repositories the release event was sent to; any
        other repository of an installation is left alone.
    """
    sent: list[str] = []
    for slug, rest in sorted(repositories.items()):
        if not slug.partition("/")[2].startswith(REPOSITORY_PREFIX):
            continue
        rest.post(
            f"repos/{slug}/dispatches",
            {
                "event_type": EVENT,
                "client_payload": {"version": version, "commit": commit},
            },
        )
        sent.append(slug)
    return sent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cli contributing role dispatch",
        description=(
            "Send the core release event through the GitHub App 'Infinito.Nexus "
            f"Roles' to every {REPOSITORY_PREFIX}* repository that installed it; "
            f"the App is read from {CLIENT_ID} and {PRIVATE_KEY}."
        ),
    )
    parser.add_argument("--version", required=True, help="the core release tag")
    parser.add_argument("--commit", required=True, help="the commit of that tag")
    args = parser.parse_args(argv)
    app = roles_app(os.environ, int(time.time()))
    if app is None:
        print(f"{CLIENT_ID} and {PRIVATE_KEY} must be set", file=sys.stderr)
        return 1
    for slug in dispatch(installed_repositories(app), args.version, args.commit):
        print(f"{EVENT} -> {slug}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
