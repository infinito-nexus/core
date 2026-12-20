# covers: roles/svc-virt-incus/** tests/unit/*/roles/svc-virt-incus/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import unittest

from tests.utils.ansible_assert import assert_task, holds, message
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.packages.registry import build_registry
from utils.packages.schema import BATCH_KEY, DISTRO_FAMILY
from utils.roles.mapping import (
    ROLE_FILE_META_MAIN,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles" / "svc-virt-incus"
TASKS = ROLE / "tasks" / "00_core.yml"
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
SERVICES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES), default_if_missing={})
DRIVER = assert_task(TASKS, "🛑 Refuse a storage driver without copy-on-write clones")


class TestIncusHost(unittest.TestCase):
    def test_copy_on_write_drivers_pass(self):
        for driver in ("btrfs", "zfs", "lvm"):
            scope = {
                "INCUS_STORAGE_POOL": {"driver": driver},
                "INCUS_COW_DRIVERS": VARS["INCUS_COW_DRIVERS"],
            }
            self.assertTrue(holds(DRIVER, scope), driver)

    def test_dir_driver_is_refused(self):
        scope = {
            "INCUS_STORAGE_POOL": {"driver": "dir"},
            "INCUS_COW_DRIVERS": VARS["INCUS_COW_DRIVERS"],
        }
        self.assertFalse(holds(DRIVER, scope))
        self.assertIn("dir driver", message(DRIVER, scope))

    def test_platforms_match_the_distribution_check(self):
        meta = load_yaml_any(str(ROLE / ROLE_FILE_META_MAIN), default_if_missing={})
        galaxy = {p["name"] for p in meta["galaxy_info"]["platforms"]}
        family_of = {
            "ArchLinux": "Archlinux",
            "Debian": "Debian",
            "Ubuntu": "Debian",
            "EL": "RedHat",
            "Fedora": "RedHat",
        }
        families = {family_of[name] for name in galaxy}
        self.assertEqual(families, set(VARS["INCUS_OS_FAMILIES"]))
        incus = build_registry(PROJECT_ROOT)["incus"]
        self.assertEqual(
            {DISTRO_FAMILY.get(key, key) for key in incus.mapping if key != BATCH_KEY},
            set(VARS["INCUS_OS_FAMILIES"]),
        )


if __name__ == "__main__":
    unittest.main()
