"""Integration guard: every ``services.<key>.enabled`` and
``services.<key>.shared`` value in ``roles/*/meta/services.yml`` MUST
be set dynamically via a Jinja ``in group_names`` expression that
references the role which provides that service.

Rationale
---------

The inventory builder is moving away from ``run_after`` as the
dependency-injection mechanism (see
``tests/integration/roles/dependencies/run_after/test_services_explicit.py``).
The single source of truth for "what gets co-deployed with this role"
is the per-role ``services`` map. To keep that map honest across hosts
with different group-membership profiles, ``enabled`` and ``shared``
MUST resolve from the host's ``group_names`` rather than being
hard-coded literals.

Required shape
--------------

For a service-key ``<key>`` whose primary provider role in the
project-wide service registry is ``<role>``::

    <key>:
      enabled: "{{ '<role>' in group_names }}"
      shared:  "{{ '<role>' in group_names }}"

Provided service keys (via the providing role's primary-entity
``provides:`` list) reference the providing role rather than the
service key itself. ``web-app-keycloak``'s primary entity declares
``provides: [sso]`` so ``services.sso.*`` in any consumer MUST
reference ``web-app-keycloak``::

    sso:
      enabled: "{{ 'web-app-keycloak' in group_names }}"
      shared:  "{{ 'web-app-keycloak' in group_names }}"
      flavor:  oidc   # or oauth2 / saml

Exemptions
----------

Two suppression placements are accepted, each with its own scope:

1. **Comment block above the service key** suppresses BOTH ``enabled``
   and ``shared`` for that service. Use this when the entire block
   stays literal (e.g. ``css``, where both flags are wired by the
   include layer)::

       # nocheck: dynamic-flag
       css:
         enabled: true
         shared: true

2. **Same line as the flag** suppresses just that one flag. Use this
   for databases, where ``enabled: true`` reflects "this role uses
   the database engine" (a static fact about the role's needs) but
   ``shared`` still resolves dynamically from group membership::

       mariadb:
         enabled: true  # nocheck: dynamic-flag
         shared: "{{ 'svc-db-mariadb' in group_names }}"
"""

from __future__ import annotations

import unittest
from typing import TYPE_CHECKING

from tests.utils.host_agent import HostAgentExemptionCases
from utils.annotations.suppress import line_has_rule
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.services.registry import (
    build_covered_key_to_role,
    build_role_to_primary_service_key,
    build_service_registry_from_roles_dir,
    is_explicit_truth,
)
from utils.roles.applications.wazuh.host_agent import is_host_agent_service
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path

ROLES_DIR = PROJECT_ROOT / "roles"

_RULE = "dynamic-flag"


def _suppressed_top_level_keys(file_path: Path) -> set[str]:
    """Return the set of top-level service keys whose preceding comment
    block carries a ``# nocheck: dynamic-flag`` (or ``# noqa:``) marker.

    A blank line between the marker and the key breaks the association,
    matching the catalog's "comment block above" semantic.
    """
    exceptions: set[str] = set()
    pending = False
    for raw_line in read_text(str(file_path)).splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("#"):
            if line_has_rule(raw_line, _RULE):
                pending = True
            continue
        if not stripped:
            pending = False
            continue
        is_top_level = not raw_line.startswith((" ", "\t"))
        if pending and is_top_level and ":" in stripped:
            key = stripped.split(":", 1)[0].strip()
            if key:
                exceptions.add(key)
        pending = False
    return exceptions


def _suppressed_inline_flags(file_path: Path) -> set[tuple[str, str]]:
    """Return ``{(service_key, flag_name)}`` for every flag whose own
    line carries ``# nocheck: dynamic-flag`` (or ``# noqa: ...``).
    This is the per-flag opt-out used by databases — ``enabled: true``
    stays literal while ``shared`` continues to resolve via
    ``in group_names``.
    """
    result: set[tuple[str, str]] = set()
    current_key: str | None = None
    for raw_line in read_text(str(file_path)).splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not raw_line.startswith((" ", "\t")) and ":" in stripped:
            current_key = stripped.split(":", 1)[0].strip() or None
            continue
        if current_key and ":" in stripped:
            head = stripped.split(":", 1)[0].strip()
            if head in {"enabled", "shared"} and line_has_rule(raw_line, _RULE):
                result.add((current_key, head))
    return result


_OFFICE_SUITE_KEYS = ("collabora", "onlyoffice")
_OFFICE_SUITE_INDIRECTION = "OFFICE_SUITE =="


def _references_role_in_group_names(value, role_name: str) -> bool:
    """Return True iff *value* is a Jinja string of the shape
    ``{{ '<role_name>' in group_names }}`` (single or double quotes)."""
    if not isinstance(value, str) or not is_explicit_truth(value):
        return False
    return f"'{role_name}'" in value or f'"{role_name}"' in value


def flag_offenders(
    role_name: str,
    data: dict,
    block_exempt: set[str],
    inline_exempt: set[tuple[str, str]],
    key_to_role: dict[str, str],
) -> list[str]:
    """
    Args:
        role_name: the role the services belong to.
        data: the parsed meta/services.yml mapping.
        block_exempt: service keys marked ``# nocheck: dynamic-flag`` above the key.
        inline_exempt: ``(service_key, flag)`` pairs marked on the flag's own line.
        key_to_role: service key to the role that provides it.

    Returns:
        The literal or mis-referenced enabled/shared flags of the role.
    """
    offenders: list[str] = []
    own_entity = entity_name(role_name)
    for service_key, entry in data.items():
        if (
            not isinstance(entry, dict)
            or service_key in block_exempt
            or service_key == own_entity
        ):
            continue
        for flag in ("enabled", "shared"):
            if flag not in entry or (service_key, flag) in inline_exempt:
                continue
            offense = _flag_offense(
                role_name, service_key, flag, entry[flag], key_to_role.get(service_key)
            )
            if offense:
                offenders.append(offense)
    return offenders


def _is_host_agent_opt_in(service_key: str, flag: str, value) -> bool:
    return (
        flag == "enabled"
        and isinstance(value, bool)
        and is_host_agent_service(service_key)
    )


def _flag_offense(
    role_name: str, service_key: str, flag: str, value, expected_role: str | None
) -> str | None:
    """
    Args:
        role_name: the role the service belongs to.
        service_key: the service the flag sits under.
        flag: ``enabled`` or ``shared``.
        value: the flag's value.
        expected_role: the role that provides the service, None when unknown.

    Returns:
        Why the enabled/shared flag is literal or mis-referenced, or None when
        the flag is fine.
    """
    if _is_host_agent_opt_in(service_key, flag, value):
        return None
    if not (isinstance(value, str) and is_explicit_truth(value)):
        return (
            f"{role_name}: services.{service_key}.{flag}={value!r} "
            f"is literal; replace with a Jinja "
            f"\"{{{{ '<role>' in group_names }}}}\" expression "
            f"(or add a `# nocheck: {_RULE}` comment above "
            f"`{service_key}:` for legitimate exceptions like "
            f"databases)."
        )
    if service_key in _OFFICE_SUITE_KEYS and _OFFICE_SUITE_INDIRECTION in value:
        return None
    if expected_role and not _references_role_in_group_names(value, expected_role):
        return (
            f"{role_name}: services.{service_key}.{flag}={value!r} "
            f"must reference `'{expected_role}' in group_names`."
        )
    return None


def _role_offenders(role_dir: Path, key_to_role: dict[str, str]) -> list[str]:
    """
    Args:
        role_dir: the role's directory.
        key_to_role: service key to the role that provides it.

    Returns:
        The flag offenders of the role directory.
    """
    role_name = role_dir.name
    services_file = role_dir / ROLE_FILE_META_SERVICES
    if not services_file.is_file():
        return []
    try:
        data = load_yaml_any(services_file, default_if_missing={}) or {}
    except Exception as exc:
        return [f"{role_name}: YAML parse error: {exc}"]
    if not isinstance(data, dict):
        return []
    return flag_offenders(
        role_name,
        data,
        _suppressed_top_level_keys(services_file),
        _suppressed_inline_flags(services_file),
        key_to_role,
    )


class TestServicesDynamicFlags(unittest.TestCase):
    def test_enabled_and_shared_use_in_group_names(self):
        registry = build_service_registry_from_roles_dir(ROLES_DIR)
        role_to_primary_key = build_role_to_primary_service_key(registry)
        primary_key_to_role = {key: role for role, key in role_to_primary_key.items()}
        key_to_role = {**build_covered_key_to_role(registry), **primary_key_to_role}

        offenders: list[str] = []
        for role_dir in sorted(p for p in ROLES_DIR.iterdir() if p.is_dir()):
            offenders.extend(_role_offenders(role_dir, key_to_role))

        if offenders:
            self.fail(
                f"services.<key>.enabled / shared MUST be dynamic "
                f"({_RULE}):\n" + "\n".join(f"  - {o}" for o in offenders)
            )


class TestHostAgentExemption(HostAgentExemptionCases, unittest.TestCase):
    def findings(self, services: dict) -> list[str]:
        return flag_offenders(
            "web-app-pixelfed", services, set(), set(), {"wazuh": "web-app-wazuh"}
        )

    def test_a_literal_shared_on_wazuh_still_fails(self):
        self.assertEqual(
            len(self.findings({"wazuh": {"enabled": True, "shared": True}})), 1
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
