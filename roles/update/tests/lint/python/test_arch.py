import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles/update/tasks/arch.yml"
HELPER = "shell/alarm_mirror.sh"


def helper_verb(task):
    script = task.get("ansible.builtin.script") or {}
    words = (script.get("cmd", "") if isinstance(script, dict) else script).split()
    return words[1] if words[:1] == [HELPER] else None


def index_of(tasks, match):
    return next(index for index, task in enumerate(tasks) if match(task))


class ArchMirrorTests(unittest.TestCase):
    def test_the_geo_host_is_demoted_before_the_databases_refresh(self):
        tasks = load_yaml_any(str(TASKS))
        demote = index_of(tasks, lambda task: helper_verb(task) == "demote")
        refresh = index_of(
            tasks,
            lambda task: (task.get("community.general.pacman") or {}).get(
                "update_cache"
            ),
        )

        self.assertLess(demote, refresh)


if __name__ == "__main__":
    unittest.main()
