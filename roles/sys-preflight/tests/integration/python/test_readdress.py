from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from utils.cache.files import read_text

from ._playbook import PLAYBOOK, plant_command, run_tasks

DRIFTED = {
    "recreatable": [{"name": "wazuh", "owners": ["wazuh", "web-app-wazuh"]}],
    "stacks": [],
}
DRIFTED_STACK = {
    "recreatable": [],
    "stacks": [
        {"stack": "wazuh", "name": "wazuh"},
        {"stack": "wazuh", "name": "wazuh-relay"},
    ],
}
FAKE = """\
#!{python}
import json
import sys
from pathlib import Path

base = Path(__file__).resolve().parent.parent
args = sys.argv[1:]
if args[0] == "ps":
    project = args[-1].rpartition("=")[2]
    for name in json.loads((base / "projects").read_text()).get(project, []):
        print(name)
else:
    with (base / "calls").open("a") as calls:
        calls.write(json.dumps(args) + "\\n")
"""


def _calls(
    projects: dict[str, list[str]],
    ownership: dict[str, Any],
    stack_host: str,
) -> list[list[str]]:
    """Args:
        projects: compose project -> its containers on the host.
        ownership: what the check found on the host.
        stack_host: the host that may remove a stack.

    Returns:
        Every changing call the fake container CLI answered, as argv lists.
    """
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        (base / "projects").write_text(json.dumps(projects), encoding="utf-8")
        plant_command(base, "container", FAKE)
        result = run_tasks(
            base,
            "networks/readdress.yml",
            {"preflight_network_ownership": ownership, "STACK_HOST": stack_host},
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        calls = base / "calls"
        if not calls.is_file():
            return []
        return [json.loads(line) for line in read_text(str(calls)).splitlines()]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestReaddress(unittest.TestCase):
    def test_every_container_of_the_project_stops_before_the_network_goes(self) -> None:
        projects = {
            "wazuh": ["manager", "exporter"],
            "web-app-wazuh": ["indexer"],
            "gitea": ["gitea"],
        }
        self.assertEqual(
            _calls(projects, DRIFTED, "localhost"),
            [
                ["stop", "--time", "600", "manager", "exporter", "indexer"],
                ["rm", "manager", "exporter", "indexer"],
                ["network", "rm", "wazuh"],
            ],
        )

    def test_a_network_without_containers_is_only_removed(self) -> None:
        self.assertEqual(_calls({}, DRIFTED, "localhost"), [["network", "rm", "wazuh"]])

    def test_a_stack_is_removed_and_awaited(self) -> None:
        self.assertEqual(
            _calls({}, DRIFTED_STACK, "localhost"),
            [
                ["stack", "rm", "wazuh"],
                [
                    "network",
                    "ls",
                    "--quiet",
                    "--filter",
                    "label=com.docker.stack.namespace=wazuh",
                ],
            ],
        )

    def test_only_the_stack_host_removes_a_stack(self) -> None:
        self.assertEqual(_calls({}, DRIFTED_STACK, "manager"), [])


if __name__ == "__main__":
    unittest.main()
