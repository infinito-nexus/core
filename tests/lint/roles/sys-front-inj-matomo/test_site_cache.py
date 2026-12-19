import importlib
import unittest

from utils.cache.files import PROJECT_ROOT

_unit = importlib.import_module(
    "tests.unit.python.roles.sys-front-inj-matomo.test_site_cache"
)
_task = _unit._task
_tasks = _unit._tasks

INSTALL_PATH = (
    PROJECT_ROOT / "roles" / "web-app-matomo" / "tasks" / "03_install_path.yml"
)


class TestMatomoDropsTheCacheBeforeReinjecting(unittest.TestCase):
    def test_the_reset_precedes_the_consumer_reinjection(self):
        tasks = _tasks(INSTALL_PATH)
        names = [str(t.get("include_tasks", "")) for t in tasks]
        reinject = names.index("08_reinject_consumers.yml")
        reset = _task(
            tasks[:reinject],
            lambda t: "matomo_site_cache" in t.get("ansible.builtin.set_fact", {}),
        )
        self.assertEqual(
            reset["ansible.builtin.set_fact"]["matomo_site_cache"]["scope"], ""
        )


if __name__ == "__main__":
    unittest.main()
