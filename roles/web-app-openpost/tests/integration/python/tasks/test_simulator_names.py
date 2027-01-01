# covers: roles/web-app-openpost/tasks/02_simulator.yml roles/web-app-openpost/vars/main.yml roles/web-app-openpost/meta/services.yml
from __future__ import annotations

import shutil
import tempfile
import unittest
from itertools import takewhile
from pathlib import Path
from typing import Any

from tests.utils import PROJECT_ROOT
from tests.utils.role.play import play_with_fake_container
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-openpost"
CHECK = "ansible.builtin.assert"


def _checks(names: list[str]) -> dict[str, Any]:
    """Args:
        names: the ``services.simulator.network_aliases`` of the inventory.

    Returns:
        What the deploy did with them before it touched the simulator.
    """
    tasks = load_yaml_any(ROLE / "tasks" / "02_simulator.yml")
    role_vars = load_yaml_any(ROLE / ROLE_FILE_VARS_MAIN)
    chosen = {
        name: value
        for name, value in role_vars.items()
        if name.startswith("OPENPOST_SIMULATOR_")
    }
    with tempfile.TemporaryDirectory() as folder:
        return play_with_fake_container(
            Path(folder),
            Path("/bin/true"),
            list(takewhile(lambda task: CHECK in task, tasks)),
            {
                **chosen,
                "application_id": "web-app-openpost",
                "OPENPOST_SIMULATOR_HOSTS": names,
            },
        )


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestSimulatorNames(unittest.TestCase):
    def test_names_without_a_mastodon_stop_the_deploy_and_say_so(self) -> None:
        run = _checks(["graph.facebook.com", "not.mastodon.example"])
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("services.simulator.network_aliases", run["output"])
        self.assertIn("mastodon.invalid", run["output"])

    def test_the_names_the_role_declares_pass(self) -> None:
        services = load_yaml_any(ROLE / ROLE_FILE_META_SERVICES)
        run = _checks(services["simulator"]["network_aliases"])
        self.assertEqual(0, run["rc"], run["output"])


if __name__ == "__main__":
    unittest.main()
