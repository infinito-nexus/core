from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_MCP

APP = "web-app-mirofish"
ROLE = PROJECT_ROOT / "roles" / APP
MCP = load_yaml(ROLE / ROLE_FILE_META_MCP)
SPEC_PATH = ROLE / "files" / "mcp" / "tools.json"
SPEC_TEXT = read_text(str(SPEC_PATH))
TOOLS = json.loads(SPEC_TEXT)
ADAPTER_FILES = PROJECT_ROOT / "roles" / "svc-ai-mcp-adapter" / "files" / "python"

EXPECTED_TOOLS = {
    "mirofish_list_simulations": "/api/simulation/list",
    "mirofish_get_simulation": "/api/simulation/{simulation_id}",
    "mirofish_get_run_status": "/api/simulation/{simulation_id}/run-status",
    "mirofish_get_timeline": "/api/simulation/{simulation_id}/timeline",
    "mirofish_list_reports": "/api/report/list",
    "mirofish_get_report": "/api/report/{report_id}",
}


def _policy():
    spec = importlib.util.spec_from_file_location(
        "mirofish_adapter_policy", ADAPTER_FILES / "policy.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ADAPTER_FILES))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(ADAPTER_FILES))
    return module


POLICY = _policy()


def contract(tools: dict) -> dict:
    """Return the startup contract the sidecar loads for a tool mapping.

    Args:
        tools: the tool mapping to ship.
    """
    return POLICY.load_contract(
        json.dumps(
            {
                "provider": APP,
                "upstream_url": "http://backend:5001",
                "auth_subject": MCP["auth_subject"],
                "mutating_tools_enabled": MCP["tools"]["mutating_tools_enabled"],
                "tools": tools,
                "limits": MCP["limits"],
                "schema_sha256": MCP["tools"]["schema_sha256"],
            }
        )
    )


class TestMcpDeclaration(unittest.TestCase):
    def test_the_surface_is_an_internal_read_only_openapi_adapter(self) -> None:
        self.assertEqual(MCP["classification"], "adapter_server")
        self.assertEqual(MCP["direction"], "server")
        self.assertEqual(MCP["implementation"], "adapter")
        self.assertEqual(MCP["adapter"]["type"], "openapi_allowlist")
        self.assertEqual(MCP["exposure"], "internal")
        self.assertEqual(MCP["auth"], "bearer_token")
        self.assertIs(MCP["tools"]["mutating_tools_enabled"], False)

    def test_the_allowlist_is_exactly_the_six_read_tools(self) -> None:
        self.assertEqual(sorted(MCP["tools"]["allowlist"]), sorted(EXPECTED_TOOLS))

    def test_the_read_probe_lists_the_simulations(self) -> None:
        self.assertEqual(
            MCP["tools"]["read_probe"]["tool"], "mirofish_list_simulations"
        )

    def test_the_contract_ships_exactly_the_allowlisted_tools(self) -> None:
        self.assertEqual(sorted(TOOLS), sorted(MCP["tools"]["allowlist"]))

    def test_every_tool_maps_to_its_get_path(self) -> None:
        for name, path in EXPECTED_TOOLS.items():
            with self.subTest(tool=name):
                self.assertEqual(TOOLS[name]["method"], "GET")
                self.assertEqual(TOOLS[name]["path"], path)


class TestMcpContractHash(unittest.TestCase):
    def test_the_specification_hash_pins_the_file_bytes(self) -> None:
        raw = SPEC_PATH.read_bytes()  # nocheck: cache-read  byte-exact digest
        digest = hashlib.sha256(raw).hexdigest()
        self.assertEqual(MCP["adapter"]["specification_sha256"], f"sha256:{digest}")

    def test_the_schema_hash_matches_the_adapter_digest(self) -> None:
        self.assertEqual(MCP["tools"]["schema_sha256"], POLICY.schema_digest(TOOLS))

    def test_the_shipped_contract_loads_without_drift(self) -> None:
        POLICY.assert_no_drift(contract(TOOLS))

    def test_a_one_byte_edit_makes_the_adapter_refuse_to_start(self) -> None:
        edited = json.loads(SPEC_TEXT.replace("/api/report/list", "/api/report/lisT"))
        with self.assertRaises(POLICY.ContractError):
            POLICY.assert_no_drift(contract(edited))

    def test_a_tool_outside_the_allowlist_is_not_callable(self) -> None:
        self.assertNotIn("mirofish_start", POLICY.listed_tools(contract(TOOLS)))


if __name__ == "__main__":
    unittest.main()
