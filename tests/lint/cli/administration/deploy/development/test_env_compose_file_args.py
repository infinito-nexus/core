from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml

_FORBIDDEN = frozenset(
    {"registry-cache", "package-cache", "package-cache-frontend", "tools"}
)


def _cache_or_tools_services(docs: dict[str, dict]) -> set[str]:
    """Args:
        docs: compose file name to its loaded content.

    Returns:
        ``file:service`` for every cache or tools service a checkout file defines.
    """
    return {
        f"{name}:{service}"
        for name, doc in docs.items()
        for service in doc.get("services") or {}
        if service in _FORBIDDEN
    }


class TestNoCheckoutCacheOrToolsService(unittest.TestCase):
    def test_no_checkout_compose_file_defines_a_cache_or_tools_service(self) -> None:
        files = [
            PROJECT_ROOT / "compose.yml",
            *(PROJECT_ROOT / "compose").glob("*.override.yml"),
        ]
        docs = {path.name: load_yaml(path) or {} for path in files}
        self.assertEqual(_cache_or_tools_services(docs), set())

    def test_a_planted_cache_service_would_be_found(self) -> None:
        docs = {"planted.override.yml": {"services": {"registry-cache": {}}}}
        self.assertEqual(
            _cache_or_tools_services(docs), {"planted.override.yml:registry-cache"}
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
