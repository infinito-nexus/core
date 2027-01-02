"""Deploy one local test system of core roles and custom roles from a lab file."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from yaml import MarkedYAMLError, YAMLError

from utils.cache import PROJECT_ROOT, ROLES_DIR
from utils.cache.applications import get_variants
from utils.cache.yaml import dump_yaml, load_yaml
from utils.domains.application_domain_index import build_domain_index
from utils.domains.list import build_applications_from_roles
from utils.roles.categories import ROLE_NAME_PATTERN
from utils.roles.custom import CUSTOM_KEY, FORK_KEY, MANIFEST_FILE, SOURCE_KEY
from utils.roles.mapping import ROLE_FILE_META_MAIN

MODES = ("initialize", "reinstall", "update")
KINDS = {"custom": list, "apps": list, "disable": list, "variant": int, "vars": dict}


@dataclass(frozen=True)
class Lab:
    """
    Args:
        custom: absolute role directories inside git checkouts, placed from
            their commit, or from their working tree while it holds changes.
        apps: core roles deployed beside the custom ones.
        disable: core services the deploy leaves out.
        variant: matrix round the deploy pins.
        vars: inventory variables laid over the dev inventory.

    Raises:
        TypeError: a field holds another kind of value.
        ValueError: a role or service has a name that ``make`` could expand.
    """

    custom: list[str]
    apps: list[str] = field(default_factory=list)
    disable: list[str] = field(default_factory=list)
    variant: int = 0
    vars: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, kind in KINDS.items():
            if type(getattr(self, name)) is not kind:
                raise TypeError(f"{name} must be a {kind.__name__}")
        for name in (*self.roles, *self.disable):
            if not ROLE_NAME_PATTERN.fullmatch(name):
                raise ValueError(
                    "an entry of custom, apps or disable is no name of a role or service"
                )

    @property
    def roles(self) -> list[str]:
        return [*self.apps, *(Path(role).name for role in self.custom)]


def read_lab(path: Path) -> Lab:
    """Args:
        path: the lab file, a YAML mapping with the fields of :class:`Lab`.

    Raises:
        SystemExit: the file is missing or no YAML mapping, names an unknown
            field, lacks the field ``custom``, or :class:`Lab` refuses a value.
    """
    try:
        given = {
            key: value for key, value in load_yaml(path).items() if value is not None
        }
        return Lab(**given)
    except YAMLError as exc:
        marked = isinstance(exc, MarkedYAMLError)
        place = f"line {exc.problem_mark.line + 1}" if marked else "one character"
        raise SystemExit(
            f"lab file {path}: {place} is no valid YAML; close every bracket and "
            "quote, and use quotes around a value that starts with a special character"
        ) from None
    except (AttributeError, OSError, TypeError, ValueError) as exc:
        raise SystemExit(
            f"lab file {path}: {exc}; use a YAML mapping with the fields "
            f"{', '.join(Lab.__dataclass_fields__)}, of which custom is required"
        ) from None


def _git(checkout: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=checkout, check=True, capture_output=True, text=True
    ).stdout.strip()


def source_of(role: Path) -> dict[str, str]:
    """Args:
        role: an absolute role directory inside a git checkout.

    Returns:
        The ``source`` of its custom-role declaration: checkout, path and,
        when the checkout holds no uncommitted change, its commit as version.

    Raises:
        SystemExit: the directory is no role, or lies in no git checkout.
    """
    if not role.is_absolute() or not (role / ROLE_FILE_META_MAIN).is_file():
        raise SystemExit(
            f"{role.name} is not an absolute role directory; name one that holds "
            f"{ROLE_FILE_META_MAIN} under custom in the lab file"
        )
    for parent in role.parents:
        if (parent / ".git").exists():
            source = {"url": str(parent), "path": str(role.relative_to(parent))}
            if _git(parent, "status", "--porcelain"):
                return source
            return {**source, "version": _git(parent, "rev-parse", "HEAD")}
    raise SystemExit(
        f"{role} lies in no git checkout; clone its repository and name the "
        "role directory of that clone in the lab file"
    )


def declaration_of(name: str, source: dict[str, str]) -> dict[str, Any]:
    """Args:
        name: the name of a custom role.
        source: its ``source``.

    Returns:
        What the inventory says about where the role comes from: a private
        role names its source, a role core's registry lists runs as a fork.
    """
    if name in load_yaml(PROJECT_ROOT / MANIFEST_FILE):
        return {
            FORK_KEY: {key: value for key, value in source.items() if key != "path"}
        }
    return {CUSTOM_KEY: True, SOURCE_KEY: source}


def inventory_vars(lab: Lab, sources: dict[str, dict[str, str]]) -> dict[str, Any]:
    """Args:
        lab: the lab.
        sources: the ``source`` of every custom role, by role name.

    Returns:
        The variables of the lab with each custom role's origin added.
    """
    applications = {
        name: dict(values or {})
        for name, values in (lab.vars.get("applications") or {}).items()
    }
    for name, source in sources.items():
        applications.setdefault(name, {}).update(declaration_of(name, source))
    return {**lab.vars, "applications": applications}


def write_declaration(
    directory: Path, roles: list[str], sources: dict[str, dict[str, str]]
) -> Path:
    """Args:
        directory: an empty directory for the inventory.
        roles: every role of the lab; each gets a group with a host, which a
            pull needs to place a role the registry lists without bundling it.
        sources: the ``source`` of every custom role, by role name.

    Returns:
        The inventory file that declares the custom roles.
    """
    (directory / "group_vars").mkdir()
    dump_yaml(
        directory / "group_vars" / "all.yml",
        {
            "applications": {
                name: declaration_of(name, source) for name, source in sources.items()
            }
        },
    )
    inventory = directory / "inventory.yml"
    hosts = {"hosts": {"localhost": {}}}
    dump_yaml(inventory, {"all": {**hosts, "children": dict.fromkeys(roles, hosts)}})
    return inventory


def variant_args(lab: Lab) -> list[str]:
    """Args:
        lab: the lab, its custom roles pulled.

    Returns:
        The ``variant`` argument of the deploy; none while every role has one
        variant, because such a deploy keeps its inventory without an index.
    """
    variants = get_variants(roles_dir=str(ROLES_DIR), readonly=True)
    several = any(len(variants.get(role) or ()) > 1 for role in lab.roles)
    return [f"variant={lab.variant}"] if several or lab.variant else []


def addresses(roles: list[str], domain: str) -> list[str]:
    """Args:
        roles: the roles whose sites are listed.
        domain: the primary domain of the stack.

    Returns:
        The canonical URLs of those roles, sorted.
    """
    index = build_domain_index(
        build_applications_from_roles(ROLES_DIR, domain),
        include_aliases=False,
    )
    return sorted(f"https://{name}/" for name, role in index.items() if role in roles)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--mode", choices=MODES, required=True)
    args = parser.parse_args(argv)
    if os.environ["INFINITO_DEPLOY_VIA_POOL"] == "true":
        raise SystemExit(
            "a pool job takes over neither the variables nor the mounts of a lab; "
            "run it on this machine with INFINITO_DEPLOY_VIA_POOL=false"
        )

    lab = read_lab(args.lab)
    sources = {Path(role).name: source_of(Path(role)) for role in lab.custom}
    env = {
        **os.environ,
        "INFINITO_EXTRA_MOUNTS": ",".join(
            sorted({source["url"] for source in sources.values()})
        ),
        "INFINITO_INVENTORY_EXTRA_VARS": json.dumps(inventory_vars(lab, sources)),
    }
    with tempfile.TemporaryDirectory() as scratch:
        inventory = write_declaration(Path(scratch), lab.roles, sources)
        subprocess.run(
            ["make", "roles-pull", f"inventory={inventory}"],
            cwd=PROJECT_ROOT,
            env=env,
            check=True,
        )
    deploy = subprocess.run(
        [
            "make",
            "compose-deploy",
            f"mode={args.mode}",
            f"apps={','.join(lab.roles)}",
            f"disable={','.join(lab.disable)}",
            *variant_args(lab),
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=False,
    )
    if deploy.returncode == 0:
        print("\n".join(addresses(lab.roles, os.environ["INFINITO_DOMAIN"])))
    return deploy.returncode
