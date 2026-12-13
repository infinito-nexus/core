from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.firewall.compile import provider_mcp_policy

AGENTS_DIR = PROJECT_ROOT / "agents"


def agent_roles(agents_dir) -> list[str]:
    """
    Args:
        agents_dir: the ``agents`` directory.

    Returns:
        Every agent role directory, sorted; ``agent_config`` refuses one
        without a configuration.
    """
    return sorted(
        path.name
        for path in (agents_dir / "roles").iterdir()
        if path.is_dir() and not path.name.startswith(("_", "."))
    )


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        terms = list(terms or [])
        if len(terms) != 1 or not str(terms[0]).strip():
            raise AnsibleError(
                "mcp_agent_policies: expected the provider's application_id, "
                "e.g. lookup('mcp_agent_policies', 'web-app-gitea')"
            )
        provider = str(terms[0]).strip()
        agents_dir = kwargs.get("agents_dir") or AGENTS_DIR
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        config = lookup_loader.get(
            "agent_config", loader=self._loader, templar=self._templar
        )
        firewall = load_yaml(agents_dir / "firewall" / "roles.yml") or {}
        codes = load_yaml(agents_dir / "codes.yml") or {}
        policies = {}
        for role in agent_roles(agents_dir):
            names = config.run(
                [role, "firewall_roles", []],
                variables=vars_,
                roles_dir=str(agents_dir / "roles"),
            )[0]
            policy = provider_mcp_policy(firewall, list(names or []), provider)
            if not policy:
                continue
            if role not in codes:
                raise AnsibleError(
                    f"mcp_agent_policies: agent role {role!r} carries mcp rules "
                    f"on {provider} but has no code in agents/codes.yml"
                )
            policies[codes[role]] = policy
        return [policies]
