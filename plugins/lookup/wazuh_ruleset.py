from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.cache import ROLES_DIR
from utils.roles.applications.wazuh.content import content_of
from utils.roles.applications.wazuh.monitoring import KEY, PROXY, WATCHER
from utils.roles.applications.wazuh.ruleset import image_powers, watched_applications
from utils.roles.entity.name import entity_name

AGENT = ("sys-svc-wazuh-agent", "services.svc-wazuh-agent")
PAGES = (WATCHER, "services.manager.content.pages")


def _roles(variables: dict[str, Any], scope: Any) -> list[str]:
    if scope == "deployment":
        return [name for name, hosts in variables["groups"].items() if hosts]
    if scope == "host":
        return list(variables["group_names"])
    raise AnsibleError(
        f"wazuh_ruleset: scope must be 'host' or 'deployment', got {scope!r}."
    )


class LookupModule(LookupBase):
    """
    Args:
        scope: ``deployment`` covers every role with hosts in ``groups``,
            ``host`` the roles in this host's ``group_names``.
        reachable: adds to every application its ``instance`` folder and, when
            its log is the one of the front proxy, its ``url``.

    Returns:
        ``{applications, integrations, images}``: the applications Wazuh reads
        as :func:`~utils.roles.applications.wazuh.ruleset.watched_applications`
        returns them, the content of the manager as
        :func:`~utils.roles.applications.wazuh.content.content_of` returns it
        for these roles, and what the containers the platform starts for itself
        may do, as
        :func:`~utils.roles.applications.wazuh.ruleset.image_powers` returns it.
        The inventory overrides what a role declares, for example
        ``applications.<role>.services.<entity>.monitoring.profile``.

    Raises:
        AnsibleError: the scope is unknown, or a contract holds a value it must
            not hold.
    """

    def run(
        self, terms: list[Any], variables: dict[str, Any] | None = None, **kwargs: Any
    ) -> list[dict[str, Any]]:
        templar = getattr(self, "_templar", None)
        variables = variables or getattr(templar, "available_variables", {}) or {}

        def look(name: str, *asked: Any) -> Any:
            return lookup_loader.get(name, loader=self._loader, templar=templar).run(
                list(asked), variables=variables
            )[0]

        def declares(role: str, key: str, default: Any) -> Any:
            entity = entity_name(role) or role
            return look("config", role, f"services.{entity}.{key}", default)

        roles = _roles(variables, kwargs.get("scope"))
        settings = look("config", *AGENT)
        try:
            applications = watched_applications(
                roles,
                lambda role: declares(role, KEY, {}),
                ROLES_DIR,
                settings["relay"]["profile"],
                deployed=lambda unit: look("unit_name", unit),
                flavor_of=lambda role: declares(role, "flavor", ""),
            )
            integrations = content_of(
                [*roles, WATCHER], ROLES_DIR, look("config", *PAGES)
            )
        except ValueError as exc:
            raise AnsibleError(f"wazuh_ruleset: {exc}") from exc
        if kwargs.get("reachable"):
            for entry in applications:
                role = entry["application"]
                entry["instance"] = look("container", role, "directories.instance")
                entry["url"] = (
                    look("tls", role, "url.base") if entry["log"] == PROXY else ""
                )
        return [
            {
                "applications": applications,
                "integrations": integrations,
                "images": image_powers(
                    settings["watch"]["powers"],
                    lambda role: look("config", role, "services"),
                ),
            }
        ]
