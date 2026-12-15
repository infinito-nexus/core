"""Lookup `playwright_order`: run each role's Playwright pass after the roles
its ``meta/tests.yml`` names under ``playwright.run_after``.

    lookup('playwright_order', roles)
    lookup('playwright_order', roles, lead=apps)

Term: the round's Playwright roles in their discovery order. Each role's
``playwright.run_after`` is read through the ``role_tests`` lookup, so a Jinja
value renders with ``application_id`` bound to that role. A named role outside
the round constrains nothing, and a role no constraint moves keeps its place.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.roles.order import stable_order_after

RUN_AFTER = "playwright.run_after"


def _role_names(role: str, value: Any, known: set[str]) -> list[str]:
    """Return *value* as the role names *role* runs after.

    Args:
        role: the role whose ``meta/tests.yml`` declared *value*.
        value: the rendered ``playwright.run_after``.
        known: every role directory under ``roles/``.

    Raises:
        AnsibleError: *value* is not a list of role names, or names a role
            that does not exist.
    """
    if not isinstance(value, list) or not all(
        isinstance(name, str) and name.strip() for name in value
    ):
        raise AnsibleError(
            f"{role}: {RUN_AFTER} in meta/tests.yml must render to a list of "
            f"role names, got {value!r}."
        )
    unknown = sorted(set(value) - known)
    if unknown:
        raise AnsibleError(f"{role}: {RUN_AFTER} names unknown roles {unknown}.")
    return value


def _with_dependencies(after: dict[str, list[str]], lead: list[str]) -> set[str]:
    """Args:
        after: per role of the round, the role names it runs after.
        lead: the roles to start from; one outside the round is dropped.

    Returns:
        The *lead* roles of the round and every role they run after,
        transitively, limited to the round.
    """
    pulled: set[str] = set()
    pending = [role for role in lead if role in after]
    while pending:
        role = pending.pop()
        if role not in pulled:
            pulled.add(role)
            pending.extend(name for name in after[role] if name in after)
    return pulled


def lead_first(
    order: list[str], after: dict[str, list[str]], lead: list[str]
) -> list[str]:
    """Args:
        order: the round in run_after order, its first role first.
        after: per role of the round, the role names it runs after.
        lead: the roles to start first; one outside the round moves nothing.

    Returns:
        The first role, then the *lead* roles of the round and every role
        they run after, transitively, then the rest, each part in *order*.
    """
    pulled = _with_dependencies(after, lead)
    head, rest = order[:1], order[1:]
    return (
        head
        + [role for role in rest if role in pulled]
        + [role for role in rest if role not in pulled]
    )


class LookupModule(LookupBase):
    def run(
        self,
        terms,
        variables: dict[str, Any] | None = None,
        lead: tuple[str, ...] | list[str] = (),
        **kwargs,
    ) -> list[list[str]]:
        if len(terms) != 1 or not isinstance(terms[0], list):
            raise AnsibleError(
                "lookup('playwright_order', roles) expects exactly one list of "
                "role names."
            )
        roles = [str(role) for role in terms[0]]
        base = (variables or {}).get("playbook_dir")
        if not base:
            raise AnsibleError(
                "lookup('playwright_order'): 'playbook_dir' is unavailable."
            )
        roles_dir = Path(str(base)) / "roles"
        known = {path.name for path in roles_dir.iterdir() if path.is_dir()}

        role_tests = lookup_loader.get(
            "role_tests", loader=self._loader, templar=self._templar
        )
        after = {
            role: _role_names(
                role,
                role_tests.run([role, RUN_AFTER], variables=variables, default=[])[0],
                known,
            )
            for role in roles
        }
        try:
            order = stable_order_after(roles, after)
        except RuntimeError as exc:
            raise AnsibleError(f"lookup('playwright_order'): {exc}") from exc
        return [lead_first(order, after, list(lead))]
