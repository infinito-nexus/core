import re
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

TASKS = PROJECT_ROOT / "roles" / "sys-sysctl" / ROLE_FILE_TASKS_MAIN


def _tasks():
    return load_yaml_any(str(TASKS))


def _calls_sysctl_module(text):
    return (
        re.search(r"^\s*(ansible\.posix\.)?sysctl:\s*$", text, re.MULTILINE) is not None
    )


class TestDropIn(unittest.TestCase):
    def test_retired_files_are_cleaned_only_after_the_apply(self):
        names = [t["name"] for t in _tasks()]
        apply = next(
            i
            for i, t in enumerate(_tasks())
            if t.get("ansible.posix.sysctl", {}).get("state") == "present"
        )
        retire = next(
            i
            for i, t in enumerate(_tasks())
            if t.get("ansible.posix.sysctl", {}).get("state") == "absent"
        )
        self.assertLess(apply, retire, names)
        self.assertFalse(_tasks()[retire]["ansible.posix.sysctl"]["reload"])


class TestConsumers(unittest.TestCase):
    def test_no_role_but_sys_sysctl_calls_the_sysctl_module(self):
        role_files = [
            rel
            for rel in (
                Path(path).resolve().relative_to(PROJECT_ROOT)
                for path in iter_project_files(extensions=(".yml",))
            )
            if rel.parts[0] == "roles"
        ]
        offenders = [
            str(rel)
            for rel in role_files
            if rel.parts[1] != "sys-sysctl"
            and _calls_sysctl_module(read_text(str(PROJECT_ROOT / rel)))
        ]
        self.assertEqual(offenders, [])

    def test_negative_control_a_direct_sysctl_call_is_detected(self):
        self.assertTrue(_calls_sysctl_module("- name: x\n  ansible.posix.sysctl:\n"))
        self.assertFalse(
            _calls_sysctl_module("- include_role:\n    name: sys-sysctl\n")
        )


if __name__ == "__main__":
    unittest.main()
