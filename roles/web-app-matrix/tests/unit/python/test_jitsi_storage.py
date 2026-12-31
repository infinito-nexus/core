# covers: roles/web-app-matrix/meta/legal.yml roles/web-app-jitsi/meta/legal.yml
from __future__ import annotations

import unittest
from typing import Any

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_LEGAL

JITSI_SOURCES = "https://github.com/jitsi/"
FACTS = ("name", "kind", "purpose", "category", "lifetime", "party")


def _storage(role: str) -> list[dict[str, Any]]:
    declaration = load_yaml(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_LEGAL)
    return declaration["storage"]


def _facts(entries: list[dict[str, Any]]) -> set[tuple[str, ...]]:
    return {tuple(entry[key] for key in FACTS) for entry in entries}


class TestTheJitsiOfMatrixStoresWhatJitsiStores(unittest.TestCase):
    def test_every_entry_read_in_jitsi_stands_the_same_way_at_the_jitsi_role(
        self,
    ) -> None:
        copies = [
            entry
            for entry in _storage("web-app-matrix")
            if entry["evidence"].startswith(JITSI_SOURCES)
        ]
        self.assertTrue(copies, "Matrix declares nothing its own Jitsi stores")
        self.assertEqual(_facts(copies) - _facts(_storage("web-app-jitsi")), set())


if __name__ == "__main__":
    unittest.main()
