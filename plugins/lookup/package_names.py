"""    {{ lookup('package_names', 'container-runtime') }}

Args:
    terms: package ids declared in a ``meta/packages.yml``.

Returns:
    One list with the names every id resolves to for the host's
    ``ansible_facts`` distribution and os_family, in declaration order.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.packages.facts import distribution_and_family
from utils.packages.registry import build_registry, project_root_from_env, resolve
from utils.packages.schema import PackagesShapeError


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[list[str]]:
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        distribution, os_family = distribution_and_family(
            vars_.get("ansible_facts") or {}
        )
        if not distribution:
            raise AnsibleError(
                "package_names: ansible_facts.distribution and os_family must be set."
            )
        try:
            registry = build_registry(project_root_from_env())
            names: list[str] = []
            for term in terms or []:
                declaration = registry.get(str(term))
                if declaration is None:
                    raise AnsibleError(
                        f"package_names: '{term}' is declared in no meta/packages.yml."
                    )
                spec = resolve(declaration, distribution, os_family)
                if spec is None:
                    raise AnsibleError(
                        f"package_names: '{term}' has no mapping for "
                        f"'{distribution}' ({os_family})."
                    )
                names.extend(spec.names)
        except PackagesShapeError as exc:
            raise AnsibleError(f"package_names: {exc}") from exc
        return [names]
