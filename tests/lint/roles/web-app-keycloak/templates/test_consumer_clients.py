from __future__ import annotations

import importlib
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VARIANTS

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-keycloak.templates.test_consumer_clients"
)
STORE_FIXTURE = _unit.STORE_FIXTURE
SEMAPHORE_DIR = PROJECT_ROOT / "roles" / "web-app-semaphore"


def semaphore_invite_client_ids() -> list[object]:
    """
    Returns:
        ``services.semaphore.workspaces.invite_client_id`` of ``web-app-semaphore``,
        first from ``meta/services.yml``, then as each variant sets it.
    """
    base = load_yaml_any(str(SEMAPHORE_DIR / ROLE_FILE_META_SERVICES))
    variants = load_yaml_any(str(SEMAPHORE_DIR / ROLE_FILE_META_VARIANTS))
    return [base["semaphore"]["workspaces"]["invite_client_id"]] + [
        (
            ((variant.get("services") or {}).get("semaphore") or {}).get("workspaces")
            or {}
        ).get("invite_client_id")
        for variant in variants
    ]


class TestStoreFixture(unittest.TestCase):
    def test_the_base_never_names_the_fixture_but_a_variant_does(self) -> None:
        base, *variants = semaphore_invite_client_ids()
        self.assertNotEqual(base, STORE_FIXTURE)
        self.assertIn(STORE_FIXTURE, variants)


if __name__ == "__main__":
    unittest.main()
