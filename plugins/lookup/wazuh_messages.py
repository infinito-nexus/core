from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.cache import ROLES_DIR
from utils.roles.applications.wazuh.messages import plan_of
from utils.roles.applications.wazuh.monitoring import WATCHER

ALERTMANAGER = "web-app-prometheus"
LANGUAGES = "services.alertmanager.messages.languages"


class LookupModule(LookupBase):
    """
    Args:
        alertmanager: ``<address>:<port>`` of the Alertmanager as the indexer
            reaches it, empty without one.

    Returns:
        What :func:`~utils.roles.applications.wazuh.messages.plan_of` returns.
        With an Alertmanager the messages go there, without one by mail, and
        without a mail server nowhere.

    Raises:
        AnsibleError: an exception of the inventory lacks something, names a
            rule that sends no message or an application that is no role.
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

        address = kwargs.get("alertmanager")
        ways: dict[str, Any] = {}
        if address:
            languages = look("config", ALERTMANAGER, LANGUAGES)
            ways["alertmanager"] = address, languages.values()
        else:
            server = look("email", WATCHER)
            if boolean(server["enabled"]):
                person = look("users", "platform_administrator")
                receiver = person.get("secondary_email") or person["email"]
                ways["mail"] = server, receiver
        roles = [name for name, hosts in variables["groups"].items() if hosts]
        try:
            plan = plan_of(
                [*roles, WATCHER],
                ROLES_DIR,
                look("config", WATCHER, "services.manager.messages"),
                look("tls", WATCHER, "url.base"),
                **ways,
            )
        except ValueError as exc:
            raise AnsibleError(f"wazuh_messages: {exc}") from exc
        return [plan]
