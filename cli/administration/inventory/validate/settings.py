from __future__ import annotations

import shlex
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.template import trust_as_template

from utils.annotations.message import throwaway_values
from utils.manager.service_rules import role_config, service_credentials
from utils.preflight.switches import PREFLIGHT_ROLE
from utils.roles.applications.forms import CREDENTIAL_LEAF_MARKERS, role_credentials

from .rendering import host_templar, inventory_sources, read_inventory

SUPPLIED = "plain"
FAULTS = (
    "{{ lookup('form_faults', group_names) if lookup('config', 'sys-preflight', "
    "'services.preflight.checks.forms.enabled') | bool else [] }}"
)


def _generated(node: Mapping, path: tuple[str, ...] = ()) -> Iterator[tuple[str, ...]]:
    """
    Args:
        node: the ``credentials`` tree of a role's ``meta/secrets.yml``.
        path: the keys that lead to ``node``.

    Returns:
        The path of every credential the provisioning generates by itself.
    """
    for key, value in node.items():
        if not isinstance(value, Mapping):
            continue
        if not CREDENTIAL_LEAF_MARKERS & set(value):
            yield from _generated(value, (*path, key))
        elif (
            "default" not in value and (value.get("algorithm") or SUPPLIED) != SUPPLIED
        ):
            yield (*path, key)


def _holds(node: Any, path: tuple[str, ...]) -> bool:
    for key in path:
        if not isinstance(node, Mapping) or key not in node:
            return False
        node = node[key]
    return True


def missing_credentials(
    applications: Mapping, roles: list[str], roles_dir: Path, command: str
) -> list[str]:
    """
    Args:
        applications: the ``applications`` the inventory sets for a host.
        roles: the roles the deploy runs on it.
        roles_dir: the repository ``roles/`` directory.
        command: the command that provisions the host, without its role.

    Returns:
        One message per role with a credential the provisioning generates and
        the inventory does not hold; it names the keys, never a value.
    """
    messages = []
    for role in sorted(roles):
        held = applications.get(role)
        generated = dict.fromkeys(
            [
                *_generated(role_credentials(roles_dir / role)),
                *(
                    (n,)
                    for n in service_credentials(role, role_config(roles_dir / role))
                ),
            ]
        )
        lacking = [
            ".".join(path)
            for path in generated
            if not _holds(held, ("secrets", "credentials", *path))
        ]
        if lacking:
            messages.append(
                f"{role} lacks the credentials {', '.join(lacking)}; add them with: "
                f"{command} --include {role}"
            )
    return messages


def _provision(inv_dir: Path, host: str, inventory_file: str) -> str:
    words = ["infinito", "administration", "inventory", "provision", str(inv_dir)]
    return shlex.join([*words, "--host", host, "--inventory-file", inventory_file])


def validate_settings(
    inv_dir, roles_dir, inventory_file=None, applications=(), limit=None
) -> list[str]:
    """
    Args:
        inv_dir: the inventory directory; every top-level ``*.yml`` with an
            ``all`` mapping counts as an inventory file.
        roles_dir: the repository ``roles/`` directory.
        inventory_file: the one inventory file of ``inv_dir`` a deploy reads,
            the only one counted then; ``None`` counts every inventory file.
        applications: the applications the deploy is limited to; the
            credentials of others are not checked then. Empty for a deploy of
            the whole server.
        limit: the host pattern the deploy is limited to; ``None`` counts
            every host.

    Returns:
        One message per role of a host that lacks a generated credential, and
        one per managed form whose values do not work out, as the pre-flight
        of the deploy names them while its check of the forms is on; none for
        a roles tree without the pre-flight role. A host whose variables do not
        resolve outside a deploy is named on stderr instead.
    """
    roles_dir = Path(roles_dir)
    plugins = roles_dir / PREFLIGHT_ROLE / "lookup_plugins"
    sources = inventory_sources(Path(inv_dir), inventory_file)
    if not (plugins / "form_faults.py").is_file() or not sources:
        return []
    loader, inventory, manager = read_inventory(sources, limit)
    lookup_loader.add_directory(str(plugins))
    errs: list[str] = []
    for host in inventory.get_hosts():
        try:
            variables = manager.get_vars(host=host)
            groups = set(variables["group_names"])
            lacking = missing_credentials(
                variables.get("applications") or {},
                list(groups.intersection(applications) if applications else groups),
                roles_dir,
                _provision(inv_dir, host.name, variables["inventory_file"]),
            )
            errs.extend(f"{host.name}: {message}" for message in lacking)
            with throwaway_values():
                faults = host_templar(loader, variables, {}, []).template(
                    trust_as_template(FAULTS)
                )
        except (AnsibleError, AttributeError) as error:
            print(
                f"Warning: {host.name}: the settings of the applications could not "
                f"be checked, the deploy checks them again: {error}",
                file=sys.stderr,
            )
            continue
        errs.extend(f"{host.name}: {message}" for message in faults)
    return errs
