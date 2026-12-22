from __future__ import annotations

import unittest

from utils.access.routes import override_keys, route_class, vhost_plan

ROUTES = {
    "paths": {
        "root": {"location": "/", "class": "internal"},
        "ui": {"location": "^~ /ui/", "class": "public"},
        "api": {"location": "^~ /api/", "class": "internal"},
        "admin": {"location": "^~ /admin/", "class": "administrator", "vhost": "admin"},
        "off": {"location": "^~ /off/", "class": "internal", "enabled": "false"},
    },
    "ports": {"litellm": {"http": "internal"}},
}
ANY_CLASSES = {"public"}


def locations(vhost: str | None, redirect: bool = False) -> list[str]:
    """
    Args:
        vhost: the ``server.vhosts`` key being rendered.
        redirect: whether the vhost only redirects.
    """
    plan = vhost_plan(ROUTES, vhost, ANY_CLASSES, redirect)
    return [route["name"] for route in plan["locations"]]


class TestVhostPlan(unittest.TestCase):
    def test_the_root_route_guards_the_root_location(self) -> None:
        self.assertEqual(
            vhost_plan(ROUTES, None, ANY_CLASSES, False)["root"], "internal"
        )

    def test_a_route_as_wide_as_the_root_renders_no_location(self) -> None:
        self.assertNotIn("api", locations(None))
        self.assertIn("ui", locations(None))

    def test_a_vhost_bound_route_renders_only_on_its_vhost(self) -> None:
        self.assertNotIn("admin", locations(None))
        self.assertIn("admin", locations("admin"))

    def test_a_disabled_route_never_renders(self) -> None:
        self.assertNotIn("off", locations("admin"))

    def test_a_redirect_vhost_renders_no_route(self) -> None:
        self.assertEqual(locations("admin", redirect=True), [])


class TestRouteClass(unittest.TestCase):
    def test_a_declared_route_answers_its_class(self) -> None:
        self.assertEqual(route_class(ROUTES, "admin"), "administrator")

    def test_an_undeclared_route_is_refused(self) -> None:
        with self.assertRaises(KeyError):
            route_class(ROUTES, "missing")


class TestOverrideKeys(unittest.TestCase):
    def test_only_declared_classes_are_overridable(self) -> None:
        keys = override_keys(ROUTES)
        self.assertIn("routes.paths.ui.class", keys)
        self.assertIn("routes.ports.litellm.http", keys)
        self.assertNotIn("routes.paths.ui.location", keys)
        self.assertNotIn("routes.paths.missing.class", keys)


if __name__ == "__main__":
    unittest.main()
