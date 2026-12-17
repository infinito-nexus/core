# covers: roles/**
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cli.build.docs.readme.official import OfficialRole, main, official_roles
from utils.cache.files import read_text
from utils.roles.custom import MANIFEST_FILE, OFFICIAL

URL = "https://github.com/acme/i8-role-demo.git"
SHA = "7dec9a5f944c6afebc088e986a6f3b3d33496c2d"
CORE_SHA = "89abcdef0123456789abcdef0123456789abcdef"
ROLE = "web-app-demo"
DEPRECATED = "web-app-cst-widgets"


def _official_entry() -> dict:
    return {
        "url": URL,
        "version": "v1.2.0",
        "commit": SHA,
        "path": f"roles/{ROLE}",
        "description": "Demo application.",
        "infinito": {"version": "v17.0.0", "commit": CORE_SHA},
        "license": "MIT",
        "maintainer": "acme",
        "status": "verified",
        "verified": {
            "run": "https://github.com/acme/i8-role-demo/actions/runs/1",  # nocheck: url
            "at": "2026-12-16",
            "jobs_sha256": "ab" * 32,
        },
        "bundled": False,
    }


class _CheckoutCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.roles = self.root / "roles"
        self.roles.mkdir()

    def registry(self, text: str) -> None:
        manifest = self.root / MANIFEST_FILE
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(text, encoding="utf-8")


class TestOfficialRoles(_CheckoutCase):
    def test_missing_registry_lists_no_role(self) -> None:
        self.assertEqual([], official_roles(self.roles))

    def test_empty_registry_lists_no_role(self) -> None:
        self.registry("---\n")
        self.assertEqual([], official_roles(self.roles))

    def test_registry_entry_becomes_an_official_row(self) -> None:
        self.registry(json.dumps({ROLE: _official_entry()}))
        self.assertEqual(
            [
                OfficialRole(
                    name=ROLE,
                    tier=OFFICIAL,
                    status="verified",
                    version="v1.2.0",
                    commit=SHA,
                    core="v17.0.0",
                    license="MIT",
                    repository=URL,
                    description="Demo application.",
                )
            ],
            official_roles(self.roles),
        )

    def test_deprecated_entry_leaves_unstated_fields_empty(self) -> None:
        self.registry(
            json.dumps(
                {
                    DEPRECATED: {
                        "url": URL,
                        "version": "v0.1.0",
                        "commit": SHA,
                        "path": f"roles/{DEPRECATED}",
                    }
                }
            )
        )
        (row,) = official_roles(self.roles)
        self.assertEqual(
            ("", "", "", ""), (row.status, row.core, row.license, row.description)
        )

    def test_refused_entry_is_not_listed(self) -> None:
        self.registry(json.dumps({ROLE: {**_official_entry(), "status": "green"}}))
        self.assertEqual([], official_roles(self.roles))


class TestMain(_CheckoutCase):
    def test_writes_every_row_as_json(self) -> None:
        self.registry(json.dumps({ROLE: _official_entry()}))
        output = self.root / "generated" / "official_roles.json"
        main(["--roles-dir", str(self.roles), "--output-file", str(output)])
        (row,) = json.loads(read_text(str(output)))
        self.assertEqual((ROLE, URL), (row["name"], row["repository"]))

    def test_empty_registry_writes_an_empty_list(self) -> None:
        output = self.root / "official_roles.json"
        main(["--roles-dir", str(self.roles), "--output-file", str(output)])
        self.assertEqual([], json.loads(read_text(str(output))))


if __name__ == "__main__":
    unittest.main()
