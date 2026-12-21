from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.menu.definition import MenuDefinitionError, MenuScope, resolve
from utils.menu.document import application_entries
from utils.menu.sources import (
    FediverseHandleError,
    contact_children,
    followus_children,
)

MENU_APPLICATION = "web-svc-menu"
ENTRIES_PATH = "services.menu.entries"
REQUIRED_KWARGS = ("applications", "contact", "protocol")


class LookupModule(LookupBase):
    """
    Usage:
      {{ lookup('menu_entries', 'bar', applications=portfolio_menu_data.menu,
                contact=service_provider.contact, protocol='https') }}

    Returns the entries of the one menu definition,
    ``applications.web-svc-menu.services.menu.entries``, that the surface
    ``bar`` or ``dashboard`` renders on this host: undeployed applications
    left out, URLs resolved, the computed groups filled in.

    Keyword arguments:
      applications: the ``menu`` list of the ``docker_cards_grouped`` lookup.
      contact: ``service_provider.contact``.
      protocol: web protocol of the Fediverse profile URLs.
    """

    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        if len(terms) != 1:
            raise AnsibleError("lookup('menu_entries', surface) expects one surface")
        missing = [key for key in REQUIRED_KWARGS if key not in kwargs]
        if missing:
            raise AnsibleError(f"lookup('menu_entries'): missing keyword {missing}")
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)
        deployed = list(variables["group_names"])

        def _run(name: str, *args: str) -> Any:
            return lookup_loader.get(name, loader=self._loader, templar=templar).run(
                list(args), variables=variables
            )[0]

        def _iframe(application_id: str) -> bool:
            return boolean(
                _run("config", application_id, "services.dashboard.enabled"),
                strict=True,
            )

        contact = dict(kwargs["contact"])
        try:
            sources = {
                "applications": application_entries(list(kwargs["applications"])),
                "followus": followus_children(
                    contact,
                    deployed=deployed,
                    protocol=str(kwargs["protocol"]),
                    iframe_of=_iframe,
                ),
                "contact": contact_children(contact),
            }
            return [
                resolve(
                    _run("config", MENU_APPLICATION, ENTRIES_PATH),
                    MenuScope(
                        surface=str(terms[0]),
                        deployed=frozenset(deployed),
                        url_of=lambda application_id: str(
                            _run("landing_url", application_id)
                        ),
                        sources=sources,
                    ),
                    f"{MENU_APPLICATION}: {ENTRIES_PATH}",
                )
            ]
        except (MenuDefinitionError, FediverseHandleError) as exc:
            raise AnsibleError(f"lookup('menu_entries'): {exc}") from exc
