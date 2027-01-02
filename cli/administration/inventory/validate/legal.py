from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from ansible.errors import AnsibleError
from ansible.template import trust_as_template

from plugins.lookup.menu_entries import MENU_APPLICATION
from utils import PROJECT_ROOT
from utils.legal.facts import declarations
from utils.legal.providers import named_by_hand, refused
from utils.legal.vocabulary import LEGAL_ROLE, load_vocabulary
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from .rendering import VAULTED, host_templar, inventory_sources, read_inventory

if TYPE_CHECKING:
    from ansible.template import Templar


def _runs_the_role(templar: Templar) -> bool:
    """
    Args:
        templar: the templar of the host; a deploy of single applications
            names them in its variable ``APPLICATIONS_WHITELIST``.
    """
    closure = templar.template(
        trust_as_template(
            "{{ lookup('application_closure', lookup('deployment').whitelist) }}"
        )
    )
    return not closure or LEGAL_ROLE in closure


def _named(templar: Templar, variable: str) -> list[str]:
    """
    Args:
        templar: the templar of one host.
        variable: a variable of the legal role that lists what stops a deploy.
    """
    return templar.template(trust_as_template(f"{{{{ {variable} }}}}"))


def _refused(templar: Templar, groups: list[str]) -> list[str]:
    """
    Args:
        templar: the templar of one host.
        groups: the groups of that host.

    Returns:
        One message per provider or processor the deploy does not accept,
        none for a value only the vault password opens.
    """
    applications, instance = (
        templar.template(trust_as_template(f"{{{{ {name} }}}}"))
        for name in ("lookup('applications')", "service_provider")
    )
    roles = declarations(applications, groups, named_by_hand(instance))
    problems = refused(roles, instance, load_vocabulary(PROJECT_ROOT))
    return [problem for problem in problems if f"`{VAULTED}`" not in problem]


def _messages(
    host: str, groups: list[str], unlinked: list[str], undeclared: list[str]
) -> list[str]:
    errs: list[str] = []
    if unlinked:
        cause = (
            "services.menu.enabled is off"
            if MENU_APPLICATION in groups
            else f"the group {MENU_APPLICATION} is missing"
        )
        errs.append(
            f"{host}: {cause}, so these sites show no link to the legal pages: "
            f"{', '.join(unlinked)}"
        )
    errs.extend(
        f"{host}: {key} is missing; list the AI or upstream providers of the role "
        "as name, country and, outside the EEA, safeguard, [] when it uses none, "
        "which svc-ai-freellmapi never does"
        for key in undeclared
    )
    return errs


def validate_legal_pages(
    inv_dir, roles_dir, inventory_file=None, applications=(), limit=None
) -> list[str]:
    """
    Args:
        inv_dir: the inventory directory; every top-level ``*.yml`` with an
            ``all`` mapping counts as an inventory file.
        roles_dir: the repository ``roles/`` directory.
        inventory_file: the one inventory file of ``inv_dir`` a deploy reads,
            the only one counted then; ``None`` counts every inventory file.
        applications: the applications the deploy is limited to; empty for a
            deploy of the whole server.
        limit: the host pattern the deploy is limited to; ``None`` counts
            every host.

    Returns:
        One message per host of the group ``web-svc-legal`` with a site that
        links no legal page, and one per provider the host leaves unnamed or
        describes wrongly; none for a roles tree without that role. Named on
        stderr instead: what a deploy of ``applications`` that does not run the
        role leaves for the next deploy of the whole server, and a host whose
        variables do not resolve outside a deploy.
    """
    role_vars_file = Path(roles_dir) / LEGAL_ROLE / ROLE_FILE_VARS_MAIN
    sources = inventory_sources(Path(inv_dir), inventory_file)
    if not role_vars_file.is_file() or not sources:
        return []
    loader, inventory, manager = read_inventory(sources, limit)
    role_vars = loader.load_from_file(str(role_vars_file), trusted_as_template=True)
    errs: list[str] = []
    if LEGAL_ROLE not in inventory.groups:
        return errs
    for host in inventory.get_hosts(LEGAL_ROLE):
        try:
            variables = manager.get_vars(host=host)
            templar = host_templar(loader, variables, role_vars, list(applications))
            unlinked = _named(templar, "LEGAL_UNLINKED_SITES")
            wrong = _refused(templar, variables["group_names"])
            undeclared = [] if wrong else _named(templar, "LEGAL_UNDECLARED_PROVIDERS")
            stops = _runs_the_role(templar)
        except (AnsibleError, AttributeError) as error:
            print(
                f"Warning: {host.name}: the legal pages could not be checked, "
                f"the deploy checks them again: {error}",
                file=sys.stderr,
            )
            continue
        found = [
            *_messages(host.name, variables["group_names"], unlinked, undeclared),
            *(f"{host.name}: {problem}" for problem in wrong),
        ]
        if stops:
            errs.extend(found)
            continue
        for message in found:
            print(
                f"Warning: {message}. This deploy does not run {LEGAL_ROLE} and "
                "goes on, a deploy of the whole server stops until it is solved",
                file=sys.stderr,
            )
    return errs
