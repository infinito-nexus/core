"""Lookup `container_logging`: the `logging:` block of a compose service.

Every container logs to journald. A role that opts into Wazuh
(`services.wazuh.enabled`) also tags its lines with its entity name, so the
host's agent can attribute them to the role.

Call site, at the service's key indentation:

    {{ lookup('container_logging') | indent(4) }}
"""

from __future__ import annotations

from typing import Any

from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.roles.entity.name import get_entity_name


def render_logging(entity_name: str, wazuh_enabled: bool) -> str:
    """Return the `logging:` block as YAML text.

    Args:
        entity_name: the tag journald gets when `wazuh_enabled` is true.
        wazuh_enabled: whether the role opted into Wazuh.
    """
    block = "logging:\n  driver: journald"
    if wazuh_enabled:
        block += f'\n  options:\n    tag: "{entity_name}"'
    return block


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        application_id = str(self._templar.template(vars_["application_id"]))
        wazuh_enabled = lookup_loader.get(
            "config", loader=self._loader, templar=self._templar
        ).run([application_id, "services.wazuh.enabled", False], variables=vars_)[0]
        return [
            render_logging(
                get_entity_name(application_id), boolean(wazuh_enabled, strict=False)
            )
        ]
