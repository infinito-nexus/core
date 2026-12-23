from __future__ import annotations

import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles/web-app-wordpress"


def _manager_tasks() -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks/07_manager_ops.yml"), default_if_missing=[])


def _option_tasks() -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks/utils/options.yml"), default_if_missing=[])


def _domain_tasks() -> list[dict]:
    return load_yaml_any(
        str(ROLE / "tasks/08_update_domain.yml"), default_if_missing=[]
    )


def _position(fragment: str, tasks: list[dict] | None = None) -> int:
    return next(
        i for i, t in enumerate(tasks or _manager_tasks()) if fragment in t["name"]
    )


class TestOrder(unittest.TestCase):
    def test_options_are_read_after_the_plugins_are_installed(self):
        self.assertLess(
            _position("Iterate through WordPress plugins"),
            _position("Converge the managed options of the WordPress site"),
        )

    def test_unread_pins_are_refused_before_any_write(self):
        self.assertLess(
            _position("Refuse a services.wordpress.options pin"),
            _position("Converge the managed options of the WordPress site"),
        )

    def test_the_multisite_state_is_checked_before_any_write(self):
        self.assertLess(
            _position("Iterate through WordPress plugins"),
            _position("Detect if WordPress is Multisite"),
        )
        self.assertLess(
            _position("Detect if WordPress is Multisite"),
            _position("Refuse a Multisite state"),
        )
        self.assertLess(
            _position("Refuse a Multisite state"),
            _position("Converge the managed options of the WordPress site"),
        )

    def test_the_translate_readback_follows_the_options_write(self):
        self.assertLess(
            _position("Converge the managed options of the WordPress site"),
            _position("Verify FreedomTranslate"),
        )

    def test_the_drift_report_runs_between_the_read_and_the_write(self):
        tasks = _option_tasks()
        self.assertLess(
            _position("Read the stored WordPress", tasks),
            _position("Report the managed WordPress", tasks),
        )
        self.assertLess(
            _position("Report the managed WordPress", tasks),
            _position("Write each managed WordPress", tasks),
        )


class TestSiteAddress(unittest.TestCase):
    def test_the_domain_update_converges_the_address_through_the_options_task(self):
        tasks = _domain_tasks()
        self.assertLess(
            _position("Get current 'home' URL", tasks),
            _position("Converge the managed site address", tasks),
        )
        self.assertLess(
            _position("Converge the managed site address", tasks),
            _position("Search-replace old", tasks),
        )


class TestManagedOptionsGuard(unittest.TestCase):
    TASK = "Hand the managed option values"

    def test_the_values_reach_the_container_before_any_wordpress_command(self):
        steps = [
            _position("Wait until the image entrypoint handed over to Apache"),
            _position("Repair the core in the volume before the health gate"),
            _position("Wait until the WordPress entrypoint has copied core"),
            _position(self.TASK),
        ]
        self.assertEqual(sorted(steps), steps)
        self.assertLess(_position(self.TASK), _position("Install declared mu-plugins"))


class TestAiEngineLock(unittest.TestCase):
    STACK_HOST = ROLE / "tasks/addons/ai-engine-stack-host.yml"
    READER = ROLE / "files/php/ai_engine/endpoint.php"

    def test_the_drift_read_runs_before_the_write_and_leaves_the_api_key_out(self):
        tasks = load_yaml_any(str(self.STACK_HOST), default_if_missing=[])
        read = _position("Read the managed AI Engine settings", tasks)
        self.assertLess(read, _position("Report the managed AI Engine settings", tasks))
        self.assertLess(
            _position("Report the managed AI Engine settings", tasks),
            _position("Point the AI Engine default environment", tasks),
        )
        self.assertNotIn("apikey", read_text(str(self.READER)))


if __name__ == "__main__":
    unittest.main()
