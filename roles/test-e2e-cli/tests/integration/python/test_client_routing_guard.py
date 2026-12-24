from __future__ import annotations

import os
import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT

_SCRIPT = PROJECT_ROOT / "roles/test-e2e-cli/files/shared/mcp/client_routing.sh"
_BASE_ENV = {
    "PATH": os.environ["PATH"],
    "MCP_CLIENT_ENABLED": "true",
    "MCP_CLIENT_CONTAINER": "client-container",
    "MCP_CLIENT_ID": "web-app-alpha",
    "MCP_CLIENT_PROBE_IMAGE": "probe:1",
    "MCP_CLIENT_DEADLINE_SECONDS": "1",
}


def _run(endpoints: str, admitting: str, enabled: str):
    """
    Args:
        endpoints: the discovered endpoint list as the env template renders it.
        admitting: the ids of the deployed providers that admit the client.
        enabled: the rendered ``MCP_CLIENT_ENABLED`` flag.

    Returns:
        The finished script process.
    """
    env = {
        **_BASE_ENV,
        "MCP_CLIENT_ENABLED": enabled,
        "MCP_CLIENT_ENDPOINTS": endpoints,
        "MCP_CLIENT_ADMITTING": admitting,
    }
    return subprocess.run(
        ["/bin/bash", str(_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class TestClientRoutingGuard(unittest.TestCase):
    def test_no_admitting_provider_skips(self) -> None:
        result = _run("[]", "[]", "true")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("SKIP", result.stdout)

    def test_an_admitting_provider_without_endpoint_fails(self) -> None:
        result = _run("[]", '["svc-db-qdrant"]', "true")
        self.assertEqual(1, result.returncode)
        self.assertIn("[FATAL] web-app-alpha", result.stderr)
        self.assertIn("svc-db-qdrant", result.stderr)

    def test_a_switched_off_client_skips(self) -> None:
        result = _run("[]", '["svc-db-qdrant"]', "false")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("SKIP", result.stdout)


if __name__ == "__main__":
    unittest.main()
