from __future__ import annotations

import importlib
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.design.companions import COMPANIONS
from utils.design.cosmos import DESIGN_PROVIDER, FLAVORS, SERVICE_KEY
from utils.design.cosmos import cosmos_flavor as _cosmos_flavor
from utils.roles.applications.services.registry import (
    build_service_registry_from_applications,
    build_service_registry_from_roles_dir,
    is_explicit_truth,
    load_applications_from_roles_dir,
    ordered_primary_service_entries,
)
from utils.roles.applications.services.resolver import ServicesResolver
from utils.roles.custom import is_pulled
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

_unit = importlib.import_module("tests.unit.python.utils.design.test_cosmos")
PROVIDER = _unit.PROVIDER
PROVIDERS = {SERVICE_KEY: PROVIDER} | {key: f"web-app-{key}" for key in COMPANIONS}


def designed_roles() -> list[str]:
    """
    Returns:
        Every in-tree role whose ``design`` service is enabled and shared on
        some node shape.
    """
    designed = []
    for path in sorted((PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_SERVICES}")):
        role = path.parent.parent.name
        entry = (load_yaml_any(str(path), default_if_missing={}) or {}).get("design")
        if (
            not is_pulled(PROJECT_ROOT / "roles", role)
            and role != DESIGN_PROVIDER
            and isinstance(entry, dict)
            and is_explicit_truth(entry.get("enabled"))
            and is_explicit_truth(entry.get("shared"))
        ):
            designed.append(role)
    return designed


def checkout(roles: Path, pulled: bool) -> None:
    """
    Args:
        roles: the empty roles directory to fill with every in-tree role.
        pulled: whether the provider roles of the sky and of its companions
            are placed beside them.
    """
    for path in sorted((PROJECT_ROOT / "roles").iterdir()):
        if path.is_dir() and not is_pulled(path.parent, path.name):
            (roles / path.name).symlink_to(path, target_is_directory=True)
    for key, provider in PROVIDERS.items() if pulled else ():
        (roles / provider / "meta").mkdir(parents=True)
        (roles / provider / "vars").mkdir()
        (roles / provider / ROLE_FILE_VARS_MAIN).write_text(
            f"application_id: {provider}\n", encoding="utf-8"
        )
        (roles / provider / ROLE_FILE_META_SERVICES).write_text(
            f"{key}:\n  enabled: true\n  shared: true\n", encoding="utf-8"
        )


class TestTheServiceResolverDeploysThePulledProviderWithEveryDesignedRole(
    unittest.TestCase
):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.roles = Path(self._tmp.name) / "roles"
        self.roles.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _ordered(self) -> dict[str, str]:
        entries = ordered_primary_service_entries(
            build_service_registry_from_roles_dir(self.roles), self.roles
        )
        return {entry["id"]: entry["role"] for entry in entries}

    def test_a_checkout_with_the_pulled_role_loads_it_for_every_designed_role(
        self,
    ) -> None:
        checkout(self.roles, pulled=True)
        ordered = self._ordered()
        self.assertEqual({key: ordered.get(key) for key in PROVIDERS}, PROVIDERS)
        resolver = ServicesResolver(self.roles)
        roles = designed_roles()
        self.assertGreater(len(roles), 80)
        for role in roles:
            with self.subTest(role=role):
                self.assertLessEqual(
                    set(PROVIDERS.values()), set(resolver.resolve_transitively(role))
                )

    def test_a_checkout_without_the_pulled_role_loads_nothing_for_the_key(
        self,
    ) -> None:
        checkout(self.roles, pulled=False)
        self.assertFalse(PROVIDERS.keys() & self._ordered().keys())
        resolver = ServicesResolver(self.roles)
        for role in designed_roles():
            with self.subTest(role=role):
                self.assertIn(DESIGN_PROVIDER, resolver.resolve_transitively(role))


class TestEveryInTreeFlavorResolves(unittest.TestCase):
    def test_every_designed_role_resolves_a_valid_flavor_and_both_occur(
        self,
    ) -> None:
        apps = load_applications_from_roles_dir(PROJECT_ROOT / "roles")
        apps[PROVIDER] = {"services": {SERVICE_KEY: {"enabled": True, "shared": True}}}
        registry = build_service_registry_from_applications(apps)
        resolved = {}
        for role in designed_roles():
            with self.subTest(role=role):
                resolved[role] = _cosmos_flavor(apps, role, registry)
                self.assertIn(resolved[role], FLAVORS)
        self.assertEqual(set(resolved.values()), set(FLAVORS))


if __name__ == "__main__":
    unittest.main()
