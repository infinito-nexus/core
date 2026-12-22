from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.cache import applications as cache_apps
from utils.cache.reset import _reset_cache_for_tests
from utils.roles.mapping import ROLE_FILE_META_ROUTES, ROLE_FILE_META_SERVICES

ROUTES = {"paths": {"api": {"location": "^~ /api/", "class": "internal"}}}


def seed(roles: Path, role: str, *, routes: bool) -> None:
    """
    Args:
        roles: the temporary roles directory.
        role: the role to create.
        routes: whether the role ships ``meta/routes.yml``.
    """
    meta = roles / role
    (meta / "meta").mkdir(parents=True)
    (meta / ROLE_FILE_META_SERVICES).write_text(
        "foo:\n  image: foo\n", encoding="utf-8"
    )
    if routes:
        (meta / ROLE_FILE_META_ROUTES).write_text(
            "paths:\n  api:\n    location: '^~ /api/'\n    class: internal\n",
            encoding="utf-8",
        )


class TestRoutesTopic(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_routes_topic_lands_in_the_payload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            roles = Path(tmp) / "roles"
            seed(roles, "web-app-routed", routes=True)
            seed(roles, "web-app-plain", routes=False)
            defaults = cache_apps.get_application_defaults(roles_dir=roles)
            self.assertEqual(defaults["web-app-routed"]["routes"], ROUTES)
            self.assertNotIn("routes", defaults["web-app-plain"])


if __name__ == "__main__":
    unittest.main()
