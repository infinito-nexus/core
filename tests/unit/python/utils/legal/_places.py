from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.applications import get_variants
from utils.cache.files import PROJECT_ROOT
from utils.legal.facts import is_on
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from collections.abc import Callable

ROLES = PROJECT_ROOT / "roles"
INJECTOR = ROLES / "sys-front-inj-legal" / ROLE_FILE_VARS_MAIN


def _places(role: str, chosen: Callable[[dict[str, Any]], bool]) -> dict[int, str]:
    """
    Args:
        role: an application id.
        chosen: answers for ``services.menu`` of a variant whether to read it.

    Returns:
        Variant index mapped to the selector the consent script of the role's
        vhost puts the legal links at, empty where it writes none.
    """
    injector = DataLoader().load_from_file(str(INJECTOR), trusted_as_template=True)
    places = {}
    for index, variant in enumerate(
        get_variants(roles_dir=str(ROLES), readonly=True)[role]
    ):
        if not chosen(variant["services"]["menu"]):
            continue
        variables = {
            "INJ_LEGAL_DECLARATION": variant["legal"],
            "INJ_LEGAL_NATIVE": injector["INJ_LEGAL_NATIVE"],
        }
        places[index] = Templar(loader=DataLoader(), variables=variables).template(
            injector["INJ_LEGAL_CONFIG"]["selector"]
        )
    return places


def places_without_bar(role: str) -> dict[int, str]:
    """
    Args:
        role: an application id.

    Returns:
        The places of the variants that switch the platform bar off.
    """
    return _places(role, lambda menu: not is_on(menu["enabled"]))


def places_with_folded_bar(role: str) -> dict[int, str]:
    """
    Args:
        role: an application id.

    Returns:
        The places of the variants whose platform bar starts folded.
    """
    return _places(
        role, lambda menu: is_on(menu["enabled"]) and is_on(menu.get("folded", False))
    )
