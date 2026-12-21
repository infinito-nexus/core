"""Lint: an MCP client proves it resolves and reaches every provider endpoint.

``mcp_servers`` hands each client the bare URL ``http://<service>:<port><path>``.
A client that is not attached to the provider's network does not fail on it:
the ``dns-search`` suffix completes the name into a public FQDN and the wildcard
record answers with the ingress address, so the call still succeeds over the
wrong route. The static network lint cannot see that a deployed client actually
holds the attachment; only the client's own resolver can.

Every client therefore carries a CLI test that drives
``shared/mcp/client_routing.sh``, which joins the client's network namespace and
fails naming the client and the provider unless each endpoint resolves inside a
network the client is attached to and accepts a connection. That needs the
client's container, so the role also declares ``cli.container_service_key``.
A client without these assets is never probed, and the gap reads like a pass.

Suppression (see ``docs/contributing/actions/testing/suppression.md``):

* ``# nocheck: mcp-client-routing-probe`` in the head of the role's ``meta/mcp.yml``.
"""

from __future__ import annotations

import unittest
from collections.abc import Mapping
from pathlib import Path

from utils.annotations.suppress import is_suppressed_in_head
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_MCP, ROLE_FILE_META_TESTS

from . import PROJECT_ROOT

_RULE = "mcp-client-routing-probe"
_CLIENT_DIRECTIONS = frozenset({"client", "both"})
_SCRIPT = "files/test/test.sh"
_ENV_TEMPLATE = "templates/test.env.j2"
_TESTS_META = ROLE_FILE_META_TESTS


def _clients() -> list[Path]:
    """
    Returns:
        The role directories that consume MCP servers.
    """
    roles_root = Path(PROJECT_ROOT, "roles")
    roles: list[Path] = []
    for mcp_path in sorted(roles_root.glob(f"*/{ROLE_FILE_META_MCP}")):
        mcp = load_yaml_any(str(mcp_path), default_if_missing={})
        if not isinstance(mcp, Mapping):
            continue
        if str(mcp.get("direction") or "").strip().lower() not in _CLIENT_DIRECTIONS:
            continue
        if is_suppressed_in_head(read_text(str(mcp_path)).splitlines(), _RULE):
            continue
        roles.append(mcp_path.parent.parent)
    return roles


def _missing_asset(role_dir: Path) -> str | None:
    """
    Args:
        role_dir: the client role's directory.

    Returns:
        Why the client has no routing probe, or None when it has one.
    """
    if not (role_dir / _SCRIPT).is_file():
        return f"missing {_SCRIPT}"
    if not (role_dir / _ENV_TEMPLATE).is_file():
        return f"missing {_ENV_TEMPLATE}, so no round ever discovers the test"
    tests = load_yaml_any(str(role_dir / _TESTS_META), default_if_missing={})
    cli = tests.get("cli") if isinstance(tests, Mapping) else None
    if not (isinstance(cli, Mapping) and cli.get("container_service_key")):
        return f"{_TESTS_META} declares no cli.container_service_key, so there is no container to probe from"
    return None


class TestMcpClientRoutingProbe(unittest.TestCase):
    def test_every_client_probes_its_provider_endpoints(self) -> None:
        offenders = [
            f"{role.name}: consumes MCP but {why}, so nothing resolves a "
            f"provider endpoint from inside the client"
            for role in _clients()
            if (why := _missing_asset(role)) is not None
        ]
        self.assertEqual(
            [],
            offenders,
            f"MCP client(s) with an unproven route ({len(offenders)}):\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )

    def test_the_scan_finds_clients(self) -> None:
        self.assertTrue(
            _clients(),
            "no MCP block declares a client, so the rule would pass vacuously; "
            "check that the scan still reads the right topic",
        )


if __name__ == "__main__":
    unittest.main()
