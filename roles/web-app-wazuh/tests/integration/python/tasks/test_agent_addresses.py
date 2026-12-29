# covers: roles/web-app-wazuh/tasks/agents/addresses.yml roles/web-app-wazuh/filter_plugins/wazuh_agents.py plugins/lookup/path_absolute.py
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.utils.local_play import run_plays, write_inventory
from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = "web-app-wazuh"
NAMED, DIALLED, EMPTY = "192.0.2.4", "node-1", "192.0.2.6"
ADDRESS = "192.0.2.5"


class TestTheAddressesAHostDialsFrom(unittest.TestCase):
    def test_a_host_is_admitted_from_where_the_inventory_says_it_is(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name in ("group_vars", "roles"):
                (work / name).symlink_to(PROJECT_ROOT / name)
            hosts = {
                NAMED: {},
                DIALLED: {"ansible_host": ADDRESS},
                EMPTY: {"ansible_host": ""},
            }
            write_inventory(work, {ROLE: [NAMED]}, hosts)
            steps = [
                {
                    "ansible.builtin.include_role": {
                        "name": ROLE,
                        "tasks_from": "agents/addresses.yml",
                    },
                    "vars": {"wazuh_agents_hosts": list(hosts)},
                },
                {
                    "ansible.builtin.copy": {
                        "content": "{{ found | to_json }}",
                        "dest": f"{work}/found.json",
                        "mode": "0600",
                    },
                    "vars": {
                        "found": "{{ wazuh_agent_hosts.results | wazuh_agent_sources }}"
                    },
                },
            ]
            play = {
                "hosts": NAMED,
                "gather_facts": False,
                "roles": [{"role": ROLE, "when": False}],
                "tasks": steps,
            }
            green, output = run_plays(work, [play], {})
            self.assertTrue(green, output)
            found = json.loads(read_text(str(work / "found.json")))
        self.assertIn(NAMED, found["ipv4"])
        self.assertIn(ADDRESS, found["ipv4"])
        self.assertNotIn(EMPTY, found["ipv4"])


if __name__ == "__main__":
    unittest.main()
