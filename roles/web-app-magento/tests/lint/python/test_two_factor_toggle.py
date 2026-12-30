from __future__ import annotations

import unittest
from typing import Any

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

_ROLE = PROJECT_ROOT / "roles" / "web-app-magento"
_TWO_FACTOR = _ROLE / "tasks" / "02_two_factor.yml"
_SETUP = _ROLE / "tasks" / "01_setup.yml"
_NGINX_REGISTERS = {"magento_nginx_restart_compose", "magento_nginx_restart_swarm"}


def _included_file(task: dict[str, Any]) -> str | None:
    include = task.get("include_tasks")
    return include.get("file") if isinstance(include, dict) else include


class TestTwoFactorToggle(unittest.TestCase):
    def test_a_fresh_install_toggles_before_nginx_routes_requests_to_php(self) -> None:
        tasks = load_yaml_any(str(_SETUP))
        toggle = next(
            (
                index
                for index, task in enumerate(tasks)
                if _included_file(task) == _TWO_FACTOR.name
            ),
            None,
        )
        self.assertIsNotNone(
            toggle, f"{_SETUP.name} does not include {_TWO_FACTOR.name}"
        )
        nginx = [
            index
            for index, task in enumerate(tasks)
            if task.get("register") in _NGINX_REGISTERS
        ]
        self.assertTrue(nginx)
        self.assertLess(
            toggle,
            min(nginx),
            "nginx only includes the Magento vhost after this reload, so a toggle "
            "before it never races a request PHP-FPM serves",
        )


if __name__ == "__main__":
    unittest.main()
