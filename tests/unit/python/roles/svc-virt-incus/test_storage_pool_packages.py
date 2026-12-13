from __future__ import annotations

import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.packages.registry import build_registry, load_references, resolve
from utils.packages.schema import DISTRO_FAMILY

from ._incus import INCUS, ROLE, evaluate

TASKS = load_yaml_any(str(ROLE / "tasks" / "00_core.yml"), default_if_missing=[])
REGISTRY = build_registry(PROJECT_ROOT)
BATCHED = {
    package_id
    for package_id in load_references(PROJECT_ROOT)[ROLE.name]
    if REGISTRY[package_id].batch
}
BTRFS = "btrfs-progs"


def _conditions(task: dict) -> list:
    when = task.get("when", [])
    return when if isinstance(when, list) else [when]


def _installed(tasks: list, driver: str, distro: str) -> set[str]:
    """Args:
        tasks: the task list of the role's core.
        driver: ``services.incus.storage_pool.driver``.
        distro: a default distribution of the deploy matrix.

    Returns:
        The distro package names the batch and the role's own installs put on
        the host.
    """
    scope = {"INCUS_STORAGE_POOL": {**INCUS["storage_pool"], "driver": driver}}
    ids = set(BATCHED)
    for task in tasks:
        install = task.get("package_install")
        if not isinstance(install, dict):
            continue
        if all(bool(evaluate(str(when), scope)) for when in _conditions(task)):
            raw = install["id"]
            ids.update(raw if isinstance(raw, list) else [raw])
    return {
        name
        for package_id in ids
        for name in resolve(REGISTRY[package_id], distro).names
    }


def _check(case: unittest.TestCase, tasks: list) -> None:
    for distro in DISTRO_FAMILY:
        case.assertIn(BTRFS, _installed(tasks, "btrfs", distro), distro)
        for driver in ("zfs", "lvm"):
            case.assertNotIn(BTRFS, _installed(tasks, driver, distro), (driver, distro))


class TestStoragePoolPackages(unittest.TestCase):
    def test_btrfs_progs_follows_the_pool_driver(self):
        _check(self, TASKS)

    def test_a_core_without_the_driver_install_fails_the_check(self):
        stripped = [task for task in TASKS if "package_install" not in task]
        with self.assertRaises(AssertionError):
            _check(self, stripped)


if __name__ == "__main__":
    unittest.main()
