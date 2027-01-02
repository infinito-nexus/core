from __future__ import annotations

import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.loader import lookup_loader
from ansible.template import trust_as_template

from plugins.filter.merge.with_defaults import merge_with_defaults
from utils.annotations.message import throwaway_values
from utils.cache.applications import get_application_defaults
from utils.manager.inventory import service_credentials
from utils.preflight.switches import PREFLIGHT_ROLE
from utils.roles.applications.forms import CREDENTIAL_LEAF_MARKERS, role_credentials
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from .recovery import provision_command
from .rendering import host_templar, inventory_sources, read_inventory

SUPPLIED = "plain"
FORMS_SWITCH = "{{ SYS_PREFLIGHT_CHECKS.forms.enabled }}"
FORM_FAULTS = "{{ lookup('form_faults', group_names) }}"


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
    applications: Mapping, roles: list[str], roles_dir: Path
) -> dict[str, list[str]]:
    """
    Args:
        applications: the ``applications`` the inventory sets for a host.
        roles: the roles the deploy runs on it.
        roles_dir: the repository ``roles/`` directory.

    Returns:
        Per role the dotted keys of the credentials the provisioning generates
        for its schema and its enabled services and the inventory does not
        hold, never a value; a role that lacks none is left out.
    """
    merged = merge_with_defaults(
        get_application_defaults(roles_dir=roles_dir), applications
    )
    missing = {}
    for role in sorted(roles):
        held = applications.get(role)
        required = [
            *_generated(role_credentials(roles_dir / role)),
            *((key,) for key in service_credentials(role, merged.get(role) or {})),
        ]
        lacking = [
            ".".join(path)
            for path in dict.fromkeys(required)
            if not _holds(held, ("secrets", "credentials", *path))
        ]
        if lacking:
            missing[role] = lacking
    return missing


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
        One message per role of a host that lacks a generated credential, with
        the command that adds it, and one per managed form whose values do not
        work out, as the pre-flight of the deploy names them while its switch
        for the forms is on; none for a roles tree without the pre-flight
        role. What does not resolve outside a deploy is named on stderr
        instead, by the kind of the error and without its text, which can hold
        a value.
    """
    roles_dir = Path(roles_dir)
    plugins = roles_dir / PREFLIGHT_ROLE / "lookup_plugins"
    sources = inventory_sources(Path(inv_dir), inventory_file)
    if not (plugins / "form_faults.py").is_file() or not sources:
        return []
    loader, inventory, manager = read_inventory(sources, limit)
    lookup_loader.add_directory(str(plugins))
    role_vars = loader.load_from_file(
        str(roles_dir / PREFLIGHT_ROLE / ROLE_FILE_VARS_MAIN), trusted_as_template=True
    )
    errs: list[str] = []
    for host in inventory.get_hosts():
        found: list[str] = []
        try:
            variables = manager.get_vars(host=host)
            groups = set(variables["group_names"])
            missing = missing_credentials(
                variables.get("applications") or {},
                list(groups.intersection(applications) if applications else groups),
                roles_dir,
            )
            found.extend(
                f"{role} lacks the credentials {', '.join(keys)}; a service that only "
                "group_vars switches on needs its switch in host_vars first; add "
                "them with: "
                + provision_command(
                    inv_dir, host.name, [role], variables["inventory_file"]
                )
                for role, keys in missing.items()
            )
            with throwaway_values():
                templar = host_templar(loader, variables, role_vars, [])
                switch = templar.template(trust_as_template(FORMS_SWITCH))
                if boolean(switch, strict=False):
                    found += templar.template(trust_as_template(FORM_FAULTS))
        except (AnsibleError, AttributeError) as error:
            print(
                f"Warning: {host.name}: the settings of the applications could not "
                f"be checked ({type(error).__name__}), the deploy checks them again",
                file=sys.stderr,
            )
        errs.extend(f"{host.name}: {message}" for message in found)
    return errs
