from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_MCP


class TestTheHiddenPathIsTheOneTheAppServes(unittest.TestCase):
    def passthrough_roles(self) -> dict[str, dict]:
        found = {}
        for meta in (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_MCP}"):
            block = load_yaml(meta)
            if (block.get("adapter") or {}).get("type") == "mcp_passthrough":
                found[meta.parent.parent.name] = block
        return found

    def test_a_passthrough_provider_says_where_its_upstream_lives(self):
        """Either on the application's own vhost, or on a separate network."""
        for role, block in self.passthrough_roles().items():
            with self.subTest(role=role):
                adapter = block["adapter"]
                self.assertTrue(
                    adapter.get("upstream_path") or adapter.get("upstream_network"),
                    f"{role} declares neither upstream_path nor upstream_network, "
                    f"so nothing states whether its native surface is exposed",
                )


if __name__ == "__main__":
    unittest.main()
