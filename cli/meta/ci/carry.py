"""Usage:
python -m cli.meta.ci.carry <inventory tree>
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from ruamel.yaml.comments import CommentedMap

from cli.administration.inventory.ruamel_io import dump_document, load_document
from utils.cache.applications import get_application_defaults
from utils.cache.files import PROJECT_ROOT
from utils.cache.users import get_user_defaults
from utils.manager.credential_key import CREDENTIALS_KEY, SECRETS_KEY

if TYPE_CHECKING:
    from collections.abc import Iterable

HOST_VARS = "host_vars"
YAML_SUFFIXES = (".yml", ".yaml")
BECOME_KEY = "ansible_become_password"
USER_SECRETS = ("password", CREDENTIALS_KEY)
ROLES_DIR = str(PROJECT_ROOT / "roles")


def _mapping(value: object) -> CommentedMap | None:
    return value if isinstance(value, dict) else None


def credentials_of(
    document: CommentedMap, applications: Iterable[str], users: Iterable[str]
) -> CommentedMap:
    """Args:
        document: one host_vars document of the baseline inventory.
        applications: application ids the tree under test knows.
        users: user ids the tree under test knows.

    Returns:
        The credentials of *document* the tree under test can take over.
    """
    known_apps, known_users = set(applications), set(users)
    kept = CommentedMap()
    if document.get(BECOME_KEY) is not None:
        kept[BECOME_KEY] = document[BECOME_KEY]
    apps = CommentedMap()
    for app_id, conf in (_mapping(document.get("applications")) or {}).items():
        secrets = _mapping((_mapping(conf) or {}).get(SECRETS_KEY))
        if app_id in known_apps and secrets and CREDENTIALS_KEY in secrets:
            apps[app_id] = CommentedMap(
                {SECRETS_KEY: CommentedMap({CREDENTIALS_KEY: secrets[CREDENTIALS_KEY]})}
            )
    if apps:
        kept["applications"] = apps
    people = CommentedMap()
    for user, conf in (_mapping(document.get("users")) or {}).items():
        entry = _mapping(conf) or {}
        secrets = CommentedMap((k, entry[k]) for k in USER_SECRETS if k in entry)
        if user in known_users and secrets:
            people[user] = secrets
    if people:
        kept["users"] = people
    return kept


def carry(tree: Path, applications: Iterable[str], users: Iterable[str]) -> None:
    """Args:
    tree: inventory tree of the baseline deploy, rewritten in place.
    applications: application ids the tree under test knows.
    users: user ids the tree under test knows.
    """
    apps, people = tuple(applications), tuple(users)
    for path in sorted(tree.rglob("*")):
        if not path.is_file() or path.suffix not in YAML_SUFFIXES:
            continue
        if path.parent.name == HOST_VARS:
            dump_document(path, credentials_of(load_document(path), apps, people))
        else:
            path.unlink()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reduce a migration baseline's inventory tree, in place, "
        "to the credentials pass 2 reuses: host_vars keep the become password "
        "and the secrets.credentials of every application and the password "
        "and credentials of every user the tree under test knows; every other "
        "YAML file goes, so init rebuilds it against the current role contract."
    )
    parser.add_argument("tree", type=Path)
    args = parser.parse_args(argv)
    if not args.tree.is_dir():
        parser.error(f"{args.tree} is no directory")
    carry(
        args.tree,
        get_application_defaults(roles_dir=ROLES_DIR),
        get_user_defaults(roles_dir=ROLES_DIR),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
