from __future__ import annotations

import argparse
import json
import os
import sys
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING

from yaml import YAMLError

from cli.administration.roles.checkout.paths import WORK_DIR
from cli.administration.roles.manifest import read_registered_declarations
from cli.administration.roles.placement import pull
from utils.cache import ROLES_DIR
from utils.roles.custom import CustomRoleError

from .declaration import (
    DECLARATION_NAME,
    DeclarationError,
    prepare,
    redact,
)
from .transport import escape

if TYPE_CHECKING:
    from collections.abc import Mapping

DECLARATION_ENV = "INFINITO_CUSTOM_ROLES_DECLARATION"  # nocheck: workflow-injected secret; a registry entry would let the .env generator write it to disk


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m cli.meta.ci.custom_roles",
        description=(
            "Pull the private custom roles a manual CI run asks for through an "
            "environment secret, without printing where they come from."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser(
        "prepare",
        help=(
            f"Write ${DECLARATION_ENV} as an inventory under --dir and write "
            "owner, repositories, roles and inventory to $GITHUB_OUTPUT."
        ),
    )
    prepare_parser.add_argument("--dir", required=True, type=Path)
    pull_parser = commands.add_parser(
        "pull", help="Place the roles a prepared inventory declares."
    )
    pull_parser.add_argument("--inventory", required=True, type=Path)
    commands.add_parser(
        "escape",
        help=(
            "Print the JSON on stdin with every string character \\u-escaped, "
            "so no mask the run registers can recur in a job output carrying it."
        ),
    )
    return parser


def _command_data(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def run_prepare(directory: Path, roles_dir: Path, env: Mapping[str, str]) -> int:
    """
    Args:
        directory: private directory the inventory is written to.
        roles_dir: the core ``roles/``.
        env: the environment holding the declaration and ``GITHUB_OUTPUT``.

    Returns:
        0, or 1 with the fault named without a source value.
    """
    try:
        prepared = prepare(
            env.get(DECLARATION_ENV, ""),
            directory,
            roles_dir,
            env.get("GITHUB_REPOSITORY_OWNER", ""),
        )
    except DeclarationError as exc:
        print(f"[ERROR] Private custom roles refused: {exc}", file=sys.stderr)
        return 1
    for mask in prepared.masks:
        print(f"::add-mask::{_command_data(mask)}", flush=True)
    outputs = {
        "owner": prepared.owner,
        "repositories": ",".join(prepared.repositories),
        "roles": " ".join(prepared.roles),
        "inventory": str(prepared.inventory),
    }
    target = env.get("GITHUB_OUTPUT")
    if target:
        with Path(target).open("a", encoding="utf-8") as handle:
            handle.writelines(f"{key}={value}\n" for key, value in outputs.items())
    print(f"{DECLARATION_NAME}: custom roles {outputs['roles']}", flush=True)
    return 0


def run_pull(inventory: Path, roles_dir: Path, work_dir: Path) -> int:
    """
    Args:
        inventory: the inventory ``prepare`` wrote.
        roles_dir: the core ``roles/``.
        work_dir: the pull's staging directory.

    Returns:
        0, or 1 with the refused role named; every printed line carries role
        names only.
    """
    declared, _errors = read_registered_declarations(inventory, roles_dir)
    masks = {
        value
        for source in declared.values()
        for value in (source.url, source.version or "", source.path)
        if value
    }
    try:
        lines = pull(inventory, roles_dir, work_dir)
    except (CustomRoleError, OSError, tarfile.TarError, YAMLError) as exc:
        reason = redact(str(exc), masks)
        print(f"[ERROR] Private custom roles refused:\n{reason}", file=sys.stderr)
        return 1
    for line in lines:
        role = line.split(":", 1)[0]
        state = "placed" if role in declared else "not declared by this run"
        print(f"custom role {role}: {state}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "prepare":
        return run_prepare(args.dir, ROLES_DIR, os.environ)
    if args.command == "escape":
        print(escape(json.loads(sys.stdin.read())))
        return 0
    return run_pull(args.inventory, ROLES_DIR, WORK_DIR)
