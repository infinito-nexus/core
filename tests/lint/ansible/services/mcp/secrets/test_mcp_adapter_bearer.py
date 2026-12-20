"""Lint: an adapter sidecar is started with the bearer its role declares.

``lookup('mcp_adapter_env', <provider>)`` reads ``ADAPTER_BEARER`` from the
``secrets.credentials`` key the provider's ``mcp.credential`` declares, and the
staging hands that mapping to ``svc-ai-mcp-adapter`` as ``mcp_adapter_env`` so
it lands in ``adapter.env``. The rule holds every adapter-fronted role to that
path: a declared ``credentials`` key, and a staging that passes the lookup,
in the svc-stack backend for a role that reaches it and in the role's own
tasks otherwise.

Suppression (see ``docs/contributing/actions/testing/suppression.md``):

* ``# nocheck: mcp-adapter-bearer`` in the head of the role's ``meta/mcp.yml``.
"""

from __future__ import annotations

import unittest
from collections.abc import Mapping
from pathlib import Path

from tests.lint.ansible.services.test_litellm_consumer_contract import (
    _reaches_the_back_unit,
)
from utils.annotations.suppress import is_suppressed_in_head
from utils.cache.files import read_text
from utils.roles.applications.mcp import MCP_SOURCE_CREDENTIALS
from utils.roles.applications.mcp_bearer import adapter_providers
from utils.roles.mapping import ROLE_FILE_META_MCP

from . import PROJECT_ROOT

_RULE = "mcp-adapter-bearer"
_BACKEND = Path(PROJECT_ROOT, "roles/svc-stack/tasks/backend.yml")
_ENV_VAR = "mcp_adapter_env:"
_ENV_LOOKUP = "lookup('mcp_adapter_env', "


def _adapter_roles() -> list[tuple[Path, Mapping]]:
    """Return the adapter-fronted roles and the credential each declares."""
    roles: list[tuple[Path, Mapping]] = []
    for name, mcp in adapter_providers().items():
        role = Path(PROJECT_ROOT, "roles", name)
        if is_suppressed_in_head(
            read_text(str(role / ROLE_FILE_META_MCP)).splitlines(), _RULE
        ):
            continue
        credential = mcp.get("credential")
        roles.append((role, credential if isinstance(credential, Mapping) else {}))
    return roles


def _stages_the_declared_env(role: Path) -> bool:
    """Return whether the staging that builds the role's sidecar passes the lookup."""
    sources = (
        [_BACKEND]
        if _reaches_the_back_unit(role)
        else sorted(role.glob("tasks/**/*.yml"))
    )
    return any(
        _ENV_VAR in line and _ENV_LOOKUP in line
        for source in sources
        for line in read_text(str(source)).splitlines()
    )


class TestMcpAdapterBearer(unittest.TestCase):
    def test_every_adapter_sidecar_serves_the_declared_bearer(self) -> None:
        offenders: list[str] = []
        for role, credential in _adapter_roles():
            if not str(credential.get("key") or "").strip():
                offenders.append(
                    f"{role.name}: fronts its MCP endpoint with an adapter but "
                    f"its mcp.credential names no key, so nothing states which "
                    f"secret a client presents"
                )
                continue
            if credential.get("source") != MCP_SOURCE_CREDENTIALS:
                offenders.append(
                    f"{role.name}: its mcp.credential reads from "
                    f"{credential.get('source')!r}, but the adapter sidecar's "
                    f"bearer is read from {MCP_SOURCE_CREDENTIALS!r}"
                )
                continue
            if not _stages_the_declared_env(role):
                offenders.append(
                    f"{role.name}: the staging of its sidecar passes no "
                    f"{_ENV_VAR} {_ENV_LOOKUP}...), so adapter.env does not "
                    f"carry the bearer its mcp block declares"
                )
        self.assertEqual(
            [],
            offenders,
            f"MCP adapter provider(s) serving the wrong credential "
            f"({len(offenders)}):\n" + "\n".join(f"  - {o}" for o in offenders),
        )

    def test_the_scan_finds_adapter_providers(self) -> None:
        self.assertTrue(
            _adapter_roles(),
            "no MCP block declares an adapter implementation, so the rule would "
            "pass vacuously; check that the scan still reads the right topic",
        )


if __name__ == "__main__":
    unittest.main()
