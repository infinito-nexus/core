# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import shutil
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from ansible.errors import AnsibleError

from plugins.lookup import design
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.design.cosmos import FLAVOR_COLORS, FLAVOR_FULL, FLAVOR_KEY, SERVICE_KEY
from utils.roles.applications.services.registry import (
    load_applications_from_roles_dir,
)
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

PROVIDER = "web-app-cst-cosmos"
WEATHER = "web-app-weather"
DESIGN = "web-svc-design"
SILENT = "web-svc-html"
FORBIDDING = "web-app-forbids-the-sky"
COLORS = "web-app-keeps-its-colors"
INVALID = "web-app-names-no-flavor"
BRANDING = {
    "logo": False,
    "title": False,
    "name": "Fixture",
    "label": "Fixture",
    "bootstrap": False,
    "slots": {},
}


def _role(roles: Path, name: str, services: str) -> None:
    (roles / name / ROLE_FILE_VARS_MAIN).parent.mkdir(parents=True)
    (roles / name / ROLE_FILE_META_SERVICES).parent.mkdir(parents=True)
    (roles / name / ROLE_FILE_VARS_MAIN).write_text(
        f"application_id: {name}\n", encoding="utf-8"
    )
    (roles / name / ROLE_FILE_META_SERVICES).write_text(services, encoding="utf-8")


def checkout(root: Path, pulled: bool, design_services: str | None = None) -> None:
    """
    Args:
        root: the empty playbook directory to fill.
        pulled: whether the cosmos provider role is placed under ``roles/``.
        design_services: the ``meta/services.yml`` of the design role, or None
            for the in-tree file.
    """
    roles = root / "roles"
    for name in (DESIGN, SILENT):
        source = PROJECT_ROOT / "roles" / name
        (roles / name / "meta").mkdir(parents=True)
        (roles / name / "vars").mkdir()
        shutil.copyfile(
            source / ROLE_FILE_VARS_MAIN, roles / name / ROLE_FILE_VARS_MAIN
        )
        shutil.copyfile(
            source / ROLE_FILE_META_SERVICES, roles / name / ROLE_FILE_META_SERVICES
        )
    if design_services is not None:
        (roles / DESIGN / ROLE_FILE_META_SERVICES).write_text(
            design_services, encoding="utf-8"
        )
    _role(roles, FORBIDDING, "cosmos:\n  enabled: false\n")
    _role(roles, COLORS, f"{SERVICE_KEY}:\n  {FLAVOR_KEY}: {FLAVOR_COLORS}\n")
    _role(roles, INVALID, f"{SERVICE_KEY}:\n  {FLAVOR_KEY}: sky\n")
    if pulled:
        _role(roles, PROVIDER, "cosmos:\n  enabled: true\n  shared: true\n")


def lookup(
    root: Path,
    application_id: str,
    domains: dict | None = None,
    variables: dict | None = None,
) -> dict:
    """
    Args:
        root: the playbook directory :func:`checkout` filled.
        application_id: the designed role to resolve.
        domains: the domain map of the host, for a role with companions.
        variables: play variables beside ``playbook_dir``.

    Returns:
        The one entry ``lookup('design', application_id)`` returns.
    """
    applications = load_applications_from_roles_dir(root / "roles")
    tree = {"img": f"/cdn/roles/{application_id}/latest/img"}
    answers = {
        "applications": applications,
        "cdn": {
            "role": {"release": tree},
            "urls": {"role": {"release": tree}},
            "relative_urls": {"role": {"release": tree}},
        },
        "domain": f"{application_id}.example",
        **({"domains": domains} if domains else {}),
    }

    def sub(_self, name, _terms, _variables):
        return answers[name]

    with (
        mock.patch.object(design.LookupModule, "_sub", sub),
        mock.patch.object(design, "resolve_branding", return_value=dict(BRANDING)),
    ):
        return design.LookupModule().run(
            [application_id],
            variables={"playbook_dir": str(root), **(variables or {})},
        )[0]


def sky(root: Path, application_id: str) -> tuple[str, str, bool]:
    """
    Args:
        root: the playbook directory :func:`checkout` filled.
        application_id: the designed role to resolve.

    Returns:
        ``(cosmos, cosmos_flavor, cosmos_sheet)`` of the lookup entry.
    """
    found = lookup(root, application_id)
    return found["cosmos"], found["cosmos_flavor"], found["cosmos_sheet"]


class TestTheDesignLookupResolvesTheProviderFromTheRolesDirectory(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_checkout_with_the_pulled_role_names_it_for_a_silent_role(self) -> None:
        checkout(self.root, pulled=True)
        self.assertEqual(lookup(self.root, SILENT)["cosmos"], PROVIDER)

    def test_a_role_that_forbids_the_sky_gets_none(self) -> None:
        checkout(self.root, pulled=True)
        self.assertEqual(lookup(self.root, FORBIDDING)["cosmos"], "")

    def test_a_checkout_without_the_pulled_role_gets_none(self) -> None:
        checkout(self.root, pulled=False)
        self.assertEqual(lookup(self.root, SILENT)["cosmos"], "")

    def test_a_design_role_that_switches_cosmos_off_gets_none(self) -> None:
        services = load_yaml_str(
            read_text(str(PROJECT_ROOT / "roles" / DESIGN / ROLE_FILE_META_SERVICES))
        )
        self.assertEqual(services["cosmos"]["enabled"], True)
        self.assertEqual(services["cosmos"]["shared"], True)
        checkout(
            self.root,
            pulled=True,
            design_services="cosmos:\n  enabled: false\n  shared: true\n",
        )
        self.assertEqual(lookup(self.root, SILENT)["cosmos"], "")


class TestTheDesignLookupNamesTheCompanionsOfTheVhost(unittest.TestCase):
    ONION = f"{'a' * 56}.onion"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        checkout(self.root, pulled=True)
        for role, key in (("web-app-cst-horizon", "horizon"), (WEATHER, "weather")):
            _role(
                self.root / "roles", role, f"{key}:\n  enabled: true\n  shared: true\n"
            )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _companions(self, vhost: str, tls: bool) -> dict:
        return lookup(
            self.root,
            SILENT,
            domains={
                role: [f"{label}.example.org", f"{label}.{self.ONION}"]
                for role, label in (
                    (SILENT, "html"),
                    ("web-app-cst-horizon", "horizon"),
                    (WEATHER, "weather"),
                )
            },
            variables={
                "DOMAIN_PRIMARY": "example.org",
                "TLS_ENABLED": tls,
                "domain": vhost,
            },
        )["companions"]

    def test_a_page_of_the_node_gets_role_and_origin_of_each(self) -> None:
        self.assertEqual(
            self._companions("html.example.org", tls=True),
            {
                "horizon": {
                    "role": "web-app-cst-horizon",
                    "origin": "https://horizon.example.org",
                },
                "weather": {"role": WEATHER, "origin": "https://weather.example.org"},
            },
        )

    def test_the_onion_of_the_same_role_gets_none(self) -> None:
        self.assertEqual(self._companions(f"html.{self.ONION}", tls=True), {})

    def test_a_node_without_https_gets_none(self) -> None:
        self.assertEqual(self._companions("html.example.org", tls=False), {})


class TestTheDesignLookupExposesTheFlavorBesideTheProvider(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_silent_role_takes_the_full_sky_of_the_design_role(self) -> None:
        checkout(self.root, pulled=True)
        self.assertEqual(sky(self.root, SILENT), (PROVIDER, FLAVOR_FULL, True))

    def test_a_role_that_keeps_its_colors_gets_no_sheet(self) -> None:
        checkout(self.root, pulled=True)
        self.assertEqual(sky(self.root, COLORS), (PROVIDER, FLAVOR_COLORS, False))
        self.assertEqual(sky(self.root, SILENT), (PROVIDER, FLAVOR_FULL, True))

    def test_without_an_active_provider_the_flavor_is_empty(self) -> None:
        checkout(self.root, pulled=True)
        self.assertEqual(sky(self.root, FORBIDDING), ("", "", False))
        unpulled = self.root / "unpulled"
        checkout(unpulled, pulled=False)
        self.assertEqual(sky(unpulled, COLORS), ("", "", False))

    def test_an_invalid_flavor_fails_naming_the_role_and_the_key(self) -> None:
        checkout(self.root, pulled=True)
        with self.assertRaisesRegex(
            AnsibleError, rf"design: {INVALID}: services\.{SERVICE_KEY}\.{FLAVOR_KEY}"
        ):
            lookup(self.root, INVALID)
        self.assertEqual(sky(self.root, SILENT), (PROVIDER, FLAVOR_FULL, True))


if __name__ == "__main__":
    unittest.main()
