"""``lookup('guide_secrets', role)``: comma-separated ``<placeholder>=<test value>``."""

from __future__ import annotations

from typing import Any

from ansible.plugins.lookup import LookupBase

from utils.cache.files import PROJECT_ROOT
from utils.roles.guide_secrets import guide_test_values


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any],
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        roles = PROJECT_ROOT / "roles"
        return [
            ",".join(
                f"{placeholder}={value}"
                for placeholder, value in sorted(
                    guide_test_values(roles / role).items()
                )
            )
            for role in terms
        ]
