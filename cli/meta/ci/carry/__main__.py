from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from ruamel.yaml.comments import CommentedMap

from cli.administration.inventory.mesh.owned import adopt_host_owned
from cli.administration.inventory.provision.email_policy import (
    held_email_policy,
    hold_email_policy,
)
from cli.administration.inventory.ruamel_io import dump_document, load_document
from utils.cache.applications import get_application_defaults
from utils.cache.files import PROJECT_ROOT
from utils.cache.users import get_user_defaults
from utils.mail.policy import POLICY_APPLICATION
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


def _app_credentials(document: CommentedMap, known: set[str]) -> CommentedMap:
    apps = CommentedMap()
    for app_id, conf in (_mapping(document.get("applications")) or {}).items():
        secrets = _mapping((_mapping(conf) or {}).get(SECRETS_KEY))
        if app_id in known and secrets and CREDENTIALS_KEY in secrets:
            apps[app_id] = CommentedMap(
                {SECRETS_KEY: CommentedMap({CREDENTIALS_KEY: secrets[CREDENTIALS_KEY]})}
            )
    return apps


def _user_credentials(document: CommentedMap, known: set[str]) -> CommentedMap:
    people = CommentedMap()
    for user, conf in (_mapping(document.get("users")) or {}).items():
        entry = _mapping(conf) or {}
        secrets = CommentedMap((k, entry[k]) for k in USER_SECRETS if k in entry)
        if user in known and secrets:
            people[user] = secrets
    return people


def credentials_of(
    document: CommentedMap, applications: Iterable[str], users: Iterable[str]
) -> CommentedMap:
    """Args:
        document: one host_vars document of the baseline inventory.
        applications: application ids the tree under test knows.
        users: user ids the tree under test knows.

    Returns:
        The credentials of *document* the tree under test can take over, the
        email policy its realm holds, which no deploy may move back, and the
        transport and mesh identity its host owns, so a node the baseline
        moved onto a mesh stays reachable and keeps its keys.
    """
    known = set(applications)
    kept = CommentedMap()
    if document.get(BECOME_KEY) is not None:
        kept[BECOME_KEY] = document[BECOME_KEY]
    sections = (
        ("applications", _app_credentials(document, known)),
        ("users", _user_credentials(document, set(users))),
    )
    for key, section in sections:
        if section:
            kept[key] = section
    held = held_email_policy(document)
    if held and POLICY_APPLICATION in known:
        hold_email_policy(kept, held)
    adopt_host_owned(kept, document)
    return kept


def inventories_of(base: Path) -> list[Path]:
    """Args:
        base: the inventory directory the deploy was handed.

    Returns:
        *base* and every ``<base>-<round>`` sibling the development init
        writes a multi-round inventory to, as far as they are directories.
    """
    prefix = f"{base.name}-"
    rounds = sorted(
        path
        for path in base.parent.glob(f"{prefix}*")
        if path.name.removeprefix(prefix).isdigit()
    )
    return [path for path in (base, *rounds) if path.is_dir()]


def carry(tree: Path, applications: Iterable[str], users: Iterable[str]) -> None:
    """
    Args:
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
        description="Reduce a migration baseline's inventory, and the round "
        "inventories beside it, in place to the credentials pass 2 reuses: "
        "host_vars keep the become password and the secrets.credentials of "
        "every application and the password and credentials of every user the "
        "tree under test knows, plus the email policy the realm holds and the "
        "transport and mesh identity their host owns; every other YAML file goes, so init rebuilds it "
        "against the current role contract."
    )
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args(argv)
    trees = inventories_of(args.inventory)
    if not trees:
        parser.error(f"{args.inventory} and its rounds are no directories")
    applications = get_application_defaults(roles_dir=ROLES_DIR)
    users = get_user_defaults(roles_dir=ROLES_DIR)
    for tree in trees:
        carry(tree, applications, users)
    return 0


if __name__ == "__main__":
    sys.exit(main())
