from __future__ import annotations

import importlib
import unittest
from typing import Any, ClassVar

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-magento.tasks.test_01_setup"
)
_magento = _unit._magento
_ROOT_ALIAS_ADVISORY_TARGET = (2, 11, 0)
_SETUP = PROJECT_ROOT / "roles" / "web-app-magento" / "tasks" / "01_setup.yml"
_READ = "🔎 Read the Composer version of Magento's PHP container"
_UPGRADE = "⬆️ Pin the Composer version of Magento's PHP container"
_PIN = "📌 Pin Magento's root composer requirements"
_INSTALL = "📦 Install Magento dependencies"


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


class TestComposerPins(unittest.TestCase):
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
