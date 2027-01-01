#!/usr/bin/env python3
"""Inventory validator orchestration: load → compare → report."""

import argparse
import sys
from pathlib import Path

# nocheck: project-root-import  sys.path bootstrap before package imports resolve
PROJECT_ROOT = Path(__file__).resolve().parents[4]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from cli.administration.inventory.validate.api import (  # noqa: E402
    legacy_api_keys,
    validate_api_keys,
)
from cli.administration.inventory.validate.applications import (  # noqa: E402
    compare_application_keys,
    read_contract,
)
from cli.administration.inventory.validate.hosts import validate_host_keys  # noqa: E402
from cli.administration.inventory.validate.loaders import (  # noqa: E402
    inventory_files,
    load_inventory_files,
    load_yaml_file,
)
from cli.administration.inventory.validate.mail import (  # noqa: E402
    validate_mail_wrapper_for_roles,
)
from cli.administration.inventory.validate.pinned_passwords import (  # noqa: E402
    validate_pinned_passwords,
)
from cli.administration.inventory.validate.removed_roles import (  # noqa: E402
    validate_removed_roles,
)
from cli.administration.inventory.validate.swarm_storage import (  # noqa: E402
    validate_swarm_storage,
)
from cli.administration.inventory.validate.topology import (  # noqa: E402
    validate_kubernetes_roles,
    validate_kubernetes_topology,
    validate_swarm_topology,
)
from cli.administration.inventory.validate.users import compare_user_keys  # noqa: E402
from cli.administration.inventory.validate.variables import (  # noqa: E402
    read_variables,
    validate_inventory_variables,
)
from utils.cache.users import get_user_defaults  # noqa: E402


def _arguments() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("inventory_dir")
    p.add_argument(
        "--roles-dir",
        default=str(PROJECT_ROOT / "roles"),
        help="Path to the repository roles directory.",
    )
    p.add_argument(
        "--inventory-file",
        default=None,
        help="The inventory file of inventory_dir a deploy reads; host checks count it alone.",
    )
    p.add_argument(
        "--limit",
        default=None,
        help=(
            "The hosts a deploy is limited to; the legal pages, settings and "
            "credentials of others are not checked."
        ),
    )
    p.add_argument(
        "--id",
        nargs="+",
        default=[],
        help=(
            "The applications a deploy is limited to; what stops only the deploy "
            "of the whole server is a warning then."
        ),
    )
    return p.parse_args()


def _fail(message: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


def _user_errors(inventory_dir: str, user_defaults: dict) -> list[str]:
    user_errs: list[str] = []
    for fpath in Path(inventory_dir).rglob("*.yml"):
        data = load_yaml_file(fpath)
        if isinstance(data, dict) and "users" in data:
            errs = compare_user_keys(data["users"], user_defaults, str(fpath))
            for e in errs:
                print(e, file=sys.stderr)
            user_errs.extend(errs)
    return user_errs


def _rendered_errors(args: argparse.Namespace) -> list[str]:
    try:
        from cli.administration.inventory.validate.legal import validate_legal_pages
        from cli.administration.inventory.validate.settings import validate_settings
    except ModuleNotFoundError as error:
        if str(error.name).partition(".")[0] != "ansible":
            raise
        print(
            "Warning: Ansible is not installed, so the legal pages were not checked "
            "and the settings of the applications neither; the deploy checks both",
            file=sys.stderr,
        )
        return []
    scope = (
        args.inventory_dir,
        args.roles_dir,
        args.inventory_file,
        args.id,
        args.limit,
    )
    return [*validate_legal_pages(*scope), *validate_settings(*scope)]


def _inventory_errors(args: argparse.Namespace, defaults: dict) -> list[str]:
    known = read_variables()
    return [
        *validate_host_keys(set(defaults), args.inventory_dir),
        *validate_kubernetes_topology(args.inventory_dir),
        *validate_kubernetes_roles(args.inventory_dir, args.roles_dir),
        *validate_swarm_topology(args.inventory_dir),
        *validate_inventory_variables(
            args.inventory_dir, known, legacy_api_keys(known)
        ),
        *validate_api_keys(args.inventory_dir),
        *validate_pinned_passwords(
            args.inventory_dir, args.roles_dir, args.inventory_file
        ),
        *validate_swarm_storage(args.inventory_dir),
        *validate_mail_wrapper_for_roles(args.inventory_dir, args.roles_dir),
        *_rendered_errors(args),
    ]


def main() -> None:
    args = _arguments()
    removed = validate_removed_roles(
        inventory_files(args.inventory_dir), args.roles_dir
    )
    if removed:
        _fail("\n\n".join(removed))
    contract = read_contract(args.roles_dir)
    user_defaults = get_user_defaults(roles_dir=args.roles_dir)
    if not contract.defaults:
        _fail("No application defaults discovered in roles directory")
    if not user_defaults:
        _fail("No user defaults discovered in roles directory")

    app_errs = [
        err
        for src, apps in load_inventory_files(args.inventory_dir).items()
        for err in compare_application_keys(apps, src, contract)
    ]
    user_errs = _user_errors(args.inventory_dir, user_defaults)
    app_errs.extend(_inventory_errors(args, contract.defaults))

    if app_errs or user_errs:
        if app_errs:
            print("Validation failed with the following issues:")
            for e in app_errs:
                print(f"- {e}")
        sys.exit(1)
    print("Inventory directory is valid against defaults and hosts.")
    sys.exit(0)


if __name__ == "__main__":
    main()
