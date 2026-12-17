import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

TASKS = PROJECT_ROOT / "roles" / "sys-sysctl" / ROLE_FILE_TASKS_MAIN


def _tasks():
    return load_yaml_any(str(TASKS))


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


if __name__ == "__main__":
    unittest.main()
