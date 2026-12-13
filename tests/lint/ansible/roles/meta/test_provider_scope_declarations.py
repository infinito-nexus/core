from __future__ import annotations

import unittest

from utils.networks.wireguard_provider_roles import (
    declared,
    role_findings,
    static_findings,
)
from utils.networks.wireguard_provider_roles import role_files as scope_files
from utils.roles.mapping import ROLE_FILE_META_NETWORKS, ROLE_FILE_TASKS_MAIN

from . import load_role_meta, role_dirs


def declared_roles() -> list[str]:
    return [
        role.name
        for role in role_dirs()
        if declared(load_role_meta(role / ROLE_FILE_META_NETWORKS) or {})
    ]


class TestProviderScopeDeclarations(unittest.TestCase):
    def test_some_role_declares_the_scope(self) -> None:
        self.assertTrue(declared_roles())

    def test_every_declared_role_passes_the_static_checks(self) -> None:
        for role in declared_roles():
            with self.subTest(role=role):
                files, networks = scope_files(role)
                self.assertEqual([], [str(f) for f in role_findings(files, networks)])

    def test_the_lint_catches_a_declared_role_that_drifts(self) -> None:
        role = declared_roles()[0]
        files, networks = scope_files(role)
        drifted = {**files, ROLE_FILE_TASKS_MAIN: "- command: docker run alpine\n"}
        self.assertNotEqual(files, drifted)
        self.assertTrue(static_findings(drifted, networks))


if __name__ == "__main__":
    unittest.main()
