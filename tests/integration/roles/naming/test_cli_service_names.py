"""Every service a CLI test enters resolves to a name.

``roles/test-e2e-cli`` hands ``cli.container_service_key`` to the
``container_service`` lookup, which stops the deploy when the service declares
no ``name``.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from plugins.lookup.container_service import _resolve_bare_name
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_TESTS


class TestCliServiceNames(unittest.TestCase):
    def test_the_service_of_every_cli_test_has_a_name(self):
        entered = 0
        for path in sorted(
            Path(PROJECT_ROOT, "roles").glob(f"*/{ROLE_FILE_META_TESTS}")
        ):
            role = path.relative_to(Path(PROJECT_ROOT, "roles")).parts[0]
            cli = (load_yaml_any(str(path), default_if_missing={}) or {}).get(
                "cli"
            ) or {}
            key = cli.get("container_service_key")
            if not key:
                continue
            entered += 1
            services = load_yaml_any(
                str(Path(PROJECT_ROOT, "roles", role, ROLE_FILE_META_SERVICES))
            )
            with self.subTest(role=role, service=key):
                self.assertTrue(
                    _resolve_bare_name({role: {"services": services}}, role, key)
                )
        self.assertTrue(entered)
