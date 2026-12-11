from __future__ import annotations

import json
import re
import shlex
import unittest
from typing import Any, ClassVar

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN
from utils.update.source import collect_entries

_ROLE = PROJECT_ROOT / "roles" / "web-app-magento"
_SETUP = _ROLE / "tasks" / "01_setup.yml"
_READ = "🔎 Read the Composer version of Magento's PHP container"
_UPGRADE = "⬆️ Pin the Composer version of Magento's PHP container"
_WAIVE = "🛡️ Waive the advisories Magento's pins step past"
_PIN = "📌 Pin Magento's root composer requirements"
_INSTALL = "📦 Install Magento dependencies"
_INLINE_ALIAS = re.compile(r"^(?P<code>\S+) as (?P<alias>\S+)$")
_FLOOR = re.compile(r"^(\^|>=)\s*(?P<floor>\d+(\.\d+)*)$")
_ROOT_ALIAS_ADVISORY_TARGET = (2, 11, 0)
_COMPOSER_VARS = (
    "MAGENTO_COMPOSER_PINS",
    "MAGENTO_COMPOSER_ADVISORY_WAIVERS",
    "MAGENTO_COMPOSER_REQUIRE",
)
_LAMINAS_FILTER = "laminas/laminas-filter"
_LAMINAS_FILTER_ADVISORY = "PKSA-xn7j-m1zk-v6f1"
_LAMINAS_FILTER_PATCHED = (2, 43, 1)
_LAMINAS_FILTER_VERSION_KEY = "laminas_filter_version"


def _magento() -> dict[str, Any]:
    """
    Returns:
        The role's ``services.magento`` meta entry.
    """
    return load_yaml(_ROLE / ROLE_FILE_META_SERVICES)["magento"]


def _tasks() -> list[dict[str, Any]]:
    """
    Returns:
        The role's setup tasks, trusted as templates.
    """
    return DataLoader().load_from_file(str(_SETUP), trusted_as_template=True)


def _task(name: str) -> dict[str, Any]:
    """
    Args:
        name: the unrendered task name.

    Returns:
        The setup task carrying that name.
    """
    return next(task for task in _tasks() if task["name"] == name)


def _templar(**variables: Any) -> Templar:
    """
    Args:
        variables: role variables on top of the container address and user.

    Returns:
        A templar for the setup tasks.
    """
    return Templar(
        loader=DataLoader(),
        variables={
            "MAGENTO_USER": "app",
            "MAGENTO_ROOT": "/var/www/html",
            "MAGENTO_PHP_CONTAINER_ADDRESS": "magento-php",
            **variables,
        },
    )


def _argv(name: str, **variables: Any) -> list[str]:
    """
    Args:
        name: the unrendered task name.
        variables: role variables the task's command reads.

    Returns:
        The task's shell command, rendered and split the way the shell splits it.
    """
    return shlex.split(
        _templar(**variables).template(_task(name)["ansible.builtin.shell"])
    )


def _operands(argv: list[str], subcommand: str) -> list[str]:
    """
    Args:
        argv: a rendered ``composer`` command line.
        subcommand: the composer command whose operands are wanted.

    Returns:
        The non-option arguments after the subcommand.
    """
    return [
        arg for arg in argv[argv.index(subcommand) + 1 :] if not arg.startswith("-")
    ]


def _requirements(require: dict[str, str]) -> list[str]:
    """
    Args:
        require: ``MAGENTO_COMPOSER_REQUIRE``, composer package name to constraint.

    Returns:
        The requirement arguments the pin task hands ``composer require``.
    """
    return _operands(_argv(_PIN, MAGENTO_COMPOSER_REQUIRE=require), "require")


def _trusted(value: Any) -> Any:
    """
    Args:
        value: a variable as ``vars/main.yml`` declares it.

    Returns:
        The value with every string in it trusted as a template.
    """
    if isinstance(value, str):
        return trust_as_template(value)
    if isinstance(value, dict):
        return {key: _trusted(item) for key, item in value.items()}
    return value


def _composer_vars(magento: dict[str, Any]) -> dict[str, Any]:
    """
    Args:
        magento: a ``services.magento`` meta entry carrying the pinned versions.

    Returns:
        The role's composer variables, rendered with those pins.
    """
    raw = load_yaml(_ROLE / ROLE_FILE_VARS_MAIN)
    rendered: dict[str, Any] = {
        "MAGENTO_PREDIS_VERSION": magento["predis_version"],
        "MAGENTO_PREDIS_ALIAS": magento["predis_alias_version"],
        "MAGENTO_LAMINAS_FILTER_VERSION": magento["laminas_filter_version"],
    }
    for name in _COMPOSER_VARS:
        rendered[name] = _templar(**rendered).template(_trusted(raw[name]))
    return rendered


def _require() -> dict[str, str]:
    """
    Returns:
        ``MAGENTO_COMPOSER_REQUIRE`` rendered with the role's pins and waivers.
    """
    return _composer_vars(_magento())["MAGENTO_COMPOSER_REQUIRE"]


def _ignored() -> list[str]:
    """
    Returns:
        The advisory IDs the waiver task writes into ``policy.advisories.ignore-id``.
    """
    setting, value = _operands(_argv(_WAIVE, **_composer_vars(_magento())), "config")
    assert setting == "policy.advisories.ignore-id"
    return json.loads(value)


def _floor(constraint: str) -> tuple[int, ...]:
    """
    Args:
        constraint: a caret or ``>=`` composer constraint.

    Returns:
        The lowest version the constraint admits.
    """
    match = _FLOOR.match(constraint)
    assert match is not None, f"{constraint!r} is no caret or >= constraint"
    return tuple(int(part) for part in match["floor"].split("."))


def _upgrades(installed: str, pinned: str) -> bool:
    """
    Args:
        installed: the Composer version the PHP container reports.
        pinned: ``MAGENTO_COMPOSER_CLI_VERSION``.

    Returns:
        Whether the upgrade task's ``when`` lets it run.
    """
    templar = _templar(
        MAGENTO_COMPOSER_CLI_VERSION=pinned,
        magento_composer_cli={
            "rc": 0,
            "stdout": f"Composer version {installed} 2026-12-09 10:00:00\n"
            "PHP version 8.5.0 (/usr/local/bin/php)",
        },
    )
    return bool(
        templar.template(trust_as_template("{{ " + _task(_UPGRADE)["when"] + " }}"))
    )


class TestComposerPins(unittest.TestCase):
    predis: ClassVar[re.Match[str] | None]

    @classmethod
    def setUpClass(cls) -> None:
        constraints = dict(arg.split(":", 1) for arg in _requirements(_require()))
        cls.predis = _INLINE_ALIAS.match(constraints["predis/predis"])

    def test_each_pin_reaches_composer_as_one_argument(self) -> None:
        self.assertEqual(
            _requirements(
                {"vendor/aliased": "1.2.3 as 0.9.0", "vendor/ranged": "^2.0 || ^3.0"}
            ),
            ["vendor/aliased:1.2.3 as 0.9.0", "vendor/ranged:^2.0 || ^3.0"],
        )

    def test_predis_is_required_through_an_inline_alias(self) -> None:
        self.assertIsNotNone(
            self.predis,
            "an inline alias is the only root requirement that lets a predis outside "
            "2.x satisfy magento/product-community-edition's ^2.0",
        )

    def test_predis_poses_as_a_2x_release(self) -> None:
        assert self.predis is not None
        self.assertEqual(
            self.predis["alias"].removeprefix("v").split(".")[0],
            "2",
            "magento/product-community-edition 2.4.9 requires predis/predis ^2.0",
        )

    def test_predis_code_is_no_2x_release(self) -> None:
        assert self.predis is not None
        self.assertNotEqual(
            self.predis["code"].removeprefix("v").split(".")[0],
            "2",
            "Packagist security advisories block every predis/predis 2.x release",
        )

    def test_the_pins_land_before_the_install_resolves(self) -> None:
        names = [task["name"] for task in _tasks()]
        self.assertLess(names.index(_PIN), names.index(_INSTALL))

    def test_every_install_run_carries_the_pins(self) -> None:
        self.assertEqual(
            _task(_PIN)["args"]["creates"],
            _task(_INSTALL)["args"]["creates"],
            "a volume whose bootstrap ran but whose install failed skips the "
            "bootstrap on the next deploy, so pins tied to the bootstrap never "
            "reach that install",
        )


class TestAdvisoryWaivers(unittest.TestCase):
    ignored: ClassVar[list[str]]
    constraints: ClassVar[dict[str, str]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.ignored = _ignored()
        cls.constraints = dict(arg.split(":", 1) for arg in _requirements(_require()))

    def test_only_the_laminas_filter_advisory_is_ignored(self) -> None:
        self.assertEqual(self.ignored, [_LAMINAS_FILTER_ADVISORY])

    def test_the_ignore_and_the_laminas_filter_pin_come_together(self) -> None:
        self.assertEqual(
            _LAMINAS_FILTER_ADVISORY in self.ignored,
            _LAMINAS_FILTER in self.constraints,
            "an ignored advisory without the pin admits the vulnerable releases, "
            "a pin without the ignore leaves every patched 2.x blocked",
        )

    def test_the_laminas_filter_pin_admits_only_patched_releases(self) -> None:
        self.assertGreaterEqual(
            _floor(self.constraints[_LAMINAS_FILTER]),
            _LAMINAS_FILTER_PATCHED,
            "GHSA-322h-373j-vqfm is patched from laminas-filter 2.43.1 on",
        )

    def test_the_updater_tracks_the_laminas_filter_pin(self) -> None:
        tracked = {
            entry.key
            for entry in collect_entries(PROJECT_ROOT)
            if entry.role == _ROLE.name
        }
        self.assertIn(_LAMINAS_FILTER_VERSION_KEY, tracked)

    def test_an_updated_laminas_filter_pin_reaches_composer(self) -> None:
        bumped = {**_magento(), _LAMINAS_FILTER_VERSION_KEY: "2.99.0"}
        require = _composer_vars(bumped)["MAGENTO_COMPOSER_REQUIRE"]
        self.assertEqual(require[_LAMINAS_FILTER], "^2.99.0")

    def test_the_waiver_lands_before_the_pin_resolves(self) -> None:
        names = [task["name"] for task in _tasks()]
        self.assertLess(names.index(_WAIVE), names.index(_PIN))

    def test_the_waiver_lands_after_the_composer_upgrade(self) -> None:
        names = [task["name"] for task in _tasks()]
        self.assertLess(names.index(_UPGRADE), names.index(_WAIVE))

    def test_every_install_run_carries_the_waiver(self) -> None:
        self.assertEqual(
            _task(_WAIVE)["args"]["creates"], _task(_PIN)["args"]["creates"]
        )


class TestComposerUpgrade(unittest.TestCase):
    pinned: ClassVar[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.pinned = str(_magento()["composer_version"])

    def test_the_pinned_composer_checks_a_root_alias_against_its_code(self) -> None:
        self.assertGreaterEqual(
            tuple(int(part) for part in self.pinned.split(".")),
            _ROOT_ALIAS_ADVISORY_TARGET,
            "Composer before 2.11.0 matches advisories against a root alias's "
            "version, so the predis alias would be blocked like the 2.x it poses as",
        )

    def test_the_upgrade_runs_as_root(self) -> None:
        argv = _argv(_UPGRADE, MAGENTO_COMPOSER_CLI_VERSION=self.pinned)
        self.assertEqual(
            argv[argv.index("--user") + 1],
            "root",
            "the image installs composer into /usr/local/bin as root before it "
            "switches to the app user",
        )

    def test_the_upgrade_installs_the_pinned_version(self) -> None:
        self.assertEqual(
            _operands(
                _argv(_UPGRADE, MAGENTO_COMPOSER_CLI_VERSION=self.pinned),
                "self-update",
            ),
            [self.pinned],
        )

    def test_a_container_on_the_pinned_version_skips_the_upgrade(self) -> None:
        self.assertFalse(_upgrades(self.pinned, self.pinned))

    def test_a_container_on_another_version_gets_the_upgrade(self) -> None:
        self.assertTrue(_upgrades("2.10.3", self.pinned))

    def test_the_version_is_read_before_the_upgrade(self) -> None:
        names = [task["name"] for task in _tasks()]
        self.assertLess(names.index(_READ), names.index(_UPGRADE))

    def test_the_upgrade_lands_before_the_pin(self) -> None:
        names = [task["name"] for task in _tasks()]
        self.assertLess(names.index(_UPGRADE), names.index(_PIN))

    def test_every_install_run_gets_the_pinned_composer(self) -> None:
        install = _task(_INSTALL)["args"]["creates"]
        for name in (_READ, _UPGRADE):
            with self.subTest(task=name):
                self.assertEqual(_task(name)["args"]["creates"], install)


if __name__ == "__main__":
    unittest.main()
