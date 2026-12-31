from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.inventory.manager import InventoryManager
from ansible.parsing.dataloader import DataLoader
from ansible.parsing.vault import EncryptedString
from ansible.plugins.loader import filter_loader, lookup_loader
from ansible.template import Templar, trust_as_template
from ansible.vars.manager import VariableManager

from plugins.lookup.menu_entries import MENU_APPLICATION
from utils import PROJECT_ROOT
from utils.env.runtime import mem_total_mb
from utils.legal.facts import declarations
from utils.legal.providers import named_by_hand, refused
from utils.legal.vocabulary import LEGAL_ROLE, load_vocabulary
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from .loaders import load_yaml_file

VAULTED = "vaulted"


def _inventory_sources(root: Path, inventory_file: str | None) -> list[str]:
    if inventory_file:
        return [str(inventory_file)]
    loaded = ((path, load_yaml_file(path)) for path in sorted(root.glob("*.yml")))
    return [
        str(path)
        for path, data in loaded
        if isinstance(data, dict) and isinstance(data.get("all"), dict)
    ]


def _without_vault(value: Any) -> Any:
    if isinstance(value, EncryptedString):
        return VAULTED
    if isinstance(value, dict):
        return {key: _without_vault(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_without_vault(item) for item in value]
    return value


def _templar(
    loader: DataLoader,
    variables: dict[str, Any],
    role_vars: dict[str, Any],
    applications: list[str],
) -> Templar:
    """
    Args:
        loader: the loader the inventory was read with.
        variables: the variables Ansible resolves for one host.
        role_vars: the ``vars/main.yml`` of the legal role.
        applications: the applications the deploy is limited to, empty for a
            deploy of the whole server.
    """
    declared = _without_vault(variables)
    scope = {
        **declared,
        **role_vars,
        "APPLICATIONS_WHITELIST": applications,
        "service_provider": declared.get("service_provider") or {},
        "ansible_facts": {
            "processor_vcpus": os.cpu_count(),
            "memtotal_mb": mem_total_mb(),
        },
    }
    return Templar(loader=loader, variables=scope)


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
    sources = _inventory_sources(Path(inv_dir), inventory_file)
    if not role_vars_file.is_file() or not sources:
        return []
    lookup_loader.add_directory(str(PROJECT_ROOT / "plugins" / "lookup"))
    filter_loader.add_directory(str(PROJECT_ROOT / "plugins" / "filter"))
    loader = DataLoader()
    loader.set_basedir(str(PROJECT_ROOT))
    inventory = InventoryManager(loader=loader, sources=sources)
    manager = VariableManager(loader=loader, inventory=inventory)
    role_vars = loader.load_from_file(str(role_vars_file), trusted_as_template=True)
    errs: list[str] = []
    if LEGAL_ROLE not in inventory.groups:
        return errs
    inventory.subset(limit)
    for host in inventory.get_hosts(LEGAL_ROLE):
        try:
            variables = manager.get_vars(host=host)
            templar = _templar(loader, variables, role_vars, list(applications))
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
