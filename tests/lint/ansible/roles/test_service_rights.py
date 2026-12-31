"""Lint: the ``rights`` block of a service names known rights and a reason.

On Kubernetes no pod runs as root, and none gets a token for the API of the
cluster. A service that cannot do without one of the two needs an entry with its
reason in the role's ``meta/services.yml``::

    <service>:
      rights:
        exception:
          reason: why this service cannot run without root
        account:
          name: the service account the role creates
          reason: what the pod asks the API of the cluster for

Only the owner of the project allows either of them. ``ALLOWED`` names the
services with such a right, so a new one shows up in the review of this file.
The render reads the same block, see :mod:`utils.kubernetes.rights`.
"""

from __future__ import annotations

import unittest
from typing import Any

from utils.cache.yaml import load_yaml_any
from utils.kubernetes.rights import problems, where
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ALLOWED: dict[str, set[tuple[str, str]]] = {
    "exception": set(),
    "account": {("svc-ai-agent-broker", "agent-broker")},
}


def _declared() -> list[tuple[str, str, Any]]:
    """
    Returns:
        Role, service and ``rights`` block of every service that has one.
    """
    roles = PROJECT_ROOT / "roles"
    return [
        (path.relative_to(roles).parts[0], name, service["rights"])
        for path in sorted(roles.glob(f"*/{ROLE_FILE_META_SERVICES}"))
        for name, service in (
            load_yaml_any(str(path), default_if_missing={}) or {}
        ).items()
        if isinstance(service, dict) and "rights" in service
    ]


class TestServiceRights(unittest.TestCase):
    def test_every_security_block_is_complete(self) -> None:
        declared = _declared()
        self.assertTrue(declared)
        offenders = [
            f"{where(role)}: {name}: {problem}"
            for role, name, rights in declared
            for problem in problems(rights)
        ]
        self.assertEqual([], offenders, "\n".join(offenders))

    def test_only_an_allowed_service_has_root_or_an_account(self) -> None:
        for right, allowed in ALLOWED.items():
            with self.subTest(right):
                held = {
                    (role, name)
                    for role, name, rights in _declared()
                    if right in rights
                }
                self.assertEqual(
                    allowed,
                    held,
                    f"rights.{right} needs the word of the owner of the project; "
                    f"ALLOWED in this file names who has it",
                )


if __name__ == "__main__":
    unittest.main()
