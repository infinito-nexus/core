from __future__ import annotations

import unittest

from utils.access.edge import CLASSES_KEY, DEFAULTS_FILE
from utils.access.routes import ROOT, role_route_errors
from utils.cache.files import iter_project_files
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_ROUTES, ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

DEFAULT_CLASSES = set(load_yaml_any(str(DEFAULTS_FILE))[CLASSES_KEY])
SERVICES = {"litellm": {"ports": {"local": {"http": 8081}}}}
OVERRIDE = "templates/proxy.conf.j2"


def route_files() -> list[str]:
    return sorted(
        path
        for path in iter_project_files(extensions=(".yml",), exclude_tests=True)
        if path.endswith("/" + ROLE_FILE_META_ROUTES)
        and path.startswith(str(PROJECT_ROOT / "roles") + "/")
    )


def role_dir_of(path: str):
    return PROJECT_ROOT / "roles" / path.split("/roles/", 1)[1].split("/", 1)[0]


def errors_of(path: str) -> list[str]:
    role_dir = role_dir_of(path)
    return role_route_errors(
        load_yaml_any(path, default_if_missing={}),
        load_yaml_any(str(role_dir / ROLE_FILE_META_SERVICES), default_if_missing={}),
        DEFAULT_CLASSES,
        role_dir.name,
    )


def unguarded_root(routes: dict, overrides: bool) -> bool:
    """
    Args:
        routes: the role's ``routes`` topic.
        overrides: whether the role ships its own proxy.conf.j2.

    Returns:
        Whether a root route would go unguarded.
    """
    return overrides and any(
        str((route or {}).get("location", "")).strip() == ROOT
        for route in (routes.get("paths") or {}).values()
    )


class TestRoleRoutes(unittest.TestCase):
    def test_every_role_route_is_well_formed(self) -> None:
        files = route_files()
        self.assertTrue(files)
        offenders = [error for path in files for error in errors_of(path)]
        self.assertEqual(offenders, [])

    def test_no_root_route_sits_on_a_role_proxy_override(self) -> None:
        offenders = [
            path
            for path in route_files()
            if unguarded_root(
                load_yaml_any(path, default_if_missing={}),
                (role_dir_of(path) / OVERRIDE).is_file(),
            )
        ]
        self.assertEqual(offenders, [])

    def test_the_root_check_catches_a_root_route_on_an_override(self) -> None:
        routes = {"paths": {"api": {"location": "/", "class": "internal"}}}
        self.assertTrue(unguarded_root(routes, True))
        self.assertFalse(unguarded_root(routes, False))

    def test_a_route_without_location_or_class_is_caught(self) -> None:
        routes = {"paths": {"api": {"class": "internal"}, "ui": {"location": "/ui"}}}
        errors = role_route_errors(routes, SERVICES, DEFAULT_CLASSES, "web-app-x")
        self.assertEqual(len(errors), 2, errors)

    def test_an_unknown_default_class_is_caught(self) -> None:
        routes = {"paths": {"api": {"location": "/api", "class": "office"}}}
        self.assertEqual(
            len(role_route_errors(routes, SERVICES, DEFAULT_CLASSES, "x")), 1
        )

    def test_a_port_key_the_services_lack_is_caught(self) -> None:
        good = {"ports": {"litellm": {"http": "internal"}}}
        bad = {"ports": {"litellm": {"grpc": "internal"}}}
        self.assertEqual(role_route_errors(good, SERVICES, DEFAULT_CLASSES, "x"), [])
        self.assertEqual(len(role_route_errors(bad, SERVICES, DEFAULT_CLASSES, "x")), 1)


if __name__ == "__main__":
    unittest.main()
