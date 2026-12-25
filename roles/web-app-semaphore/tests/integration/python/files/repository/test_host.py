from __future__ import annotations

import fnmatch
import unittest
from types import SimpleNamespace

from plugins.lookup.unit_name import LookupModule
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from .._script_shims import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    host_env,
)
from .._semaphore_fake import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    WORKSPACE_ID,
)
from ._recorded_task import host_task

BACKUP_ROLE = PROJECT_ROOT / "roles" / "svc-bkp-volume-2-local"


def backup_unit():
    """Returns:
    The name a deploy installs the volume backup unit under.
    """
    lookup = LookupModule()
    lookup._templar = SimpleNamespace(
        available_variables={"SYS_SERVICE_VERSION_SUFFIX": ".17.0.0.example.org"}
    )
    lookup.set_options = lambda **_: None
    role = load_yaml_any(str(BACKUP_ROLE / ROLE_FILE_VARS_MAIN))
    return lookup.run([role["application_id"]])[0]


class HostScriptTests(unittest.TestCase):
    def setUp(self):
        self.task = host_task(self)

    def test_an_unknown_action_calls_no_program(self):
        done = self.task.run("host.sh", host_env(), "reboot")
        self.assertEqual(self.task.names(), [])
        self.assertIn("host.sh: unknown action 'reboot'", done.stderr)
        self.assertEqual(done.returncode, 2, done.stderr)

    def test_an_inventory_the_checkout_lacks_ends_the_task_before_its_key(self):
        env = host_env(WORKSPACE_INVENTORY_FILE="gone.yml", WORKSPACE=WORKSPACE_ID)
        done = self.task.run("host.sh", env, "backup")
        self.assertEqual(set(self.task.names()), {"git"})
        self.assertIn("the inventory repository holds no gone.yml", done.stderr)
        self.assertEqual(done.returncode, 2, done.stderr)

    def test_the_backup_starts_the_unit_a_deploy_installs(self):
        done = self.task.run("host.sh", host_env(WORKSPACE=WORKSPACE_ID), "backup")
        self.assertEqual(done.returncode, 0, done.stderr)
        command = self.task.call("ansible")["argv"][-1]
        self.assertTrue(
            any(fnmatch.fnmatch(backup_unit(), word) for word in command.split()),
            f"'{command}' starts no {backup_unit()}",
        )


if __name__ == "__main__":
    unittest.main()
