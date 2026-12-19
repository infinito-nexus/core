import tempfile
import unittest
from pathlib import Path

from ansible.errors import AnsibleError

from plugins.lookup.wazuh_stage_hooks import LookupModule, hook_roles
from utils import PROJECT_ROOT


class TestStageHooks(unittest.TestCase):
    def test_finds_only_roles_with_that_hook_in_name_order(self):
        with tempfile.TemporaryDirectory() as td:
            roles = Path(td)
            for role, point in (
                ("b-role", "destructor"),
                ("a-role", "destructor"),
                ("c-role", "constructor"),
            ):
                hook = roles / role / "tasks" / "hooks" / f"{point}.yml"
                hook.parent.mkdir(parents=True)
                hook.write_text("---\n", encoding="utf-8")
            (roles / "d-role" / "tasks").mkdir(parents=True)
            self.assertEqual(hook_roles(roles, "destructor"), ["a-role", "b-role"])
            self.assertEqual(hook_roles(roles, "backend"), [])

    def test_run_reads_the_roles_below_playbook_dir(self):
        with tempfile.TemporaryDirectory() as td:
            hook = Path(td) / "roles" / "a-role" / "tasks" / "hooks" / "backend.yml"
            hook.parent.mkdir(parents=True)
            hook.write_text("---\n", encoding="utf-8")
            self.assertEqual(
                LookupModule().run([" backend "], {"playbook_dir": td}), ["a-role"]
            )

    def test_rejects_anything_but_one_hook_point(self):
        with self.assertRaises(AnsibleError):
            LookupModule().run([], {"playbook_dir": str(PROJECT_ROOT)})


if __name__ == "__main__":
    unittest.main()
