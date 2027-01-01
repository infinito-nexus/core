"""Every failover suite playbook gathers hardware facts before its tasks.

`lookup('config')` sizes services through `lookup('resource')`, which refuses
a remote host without its `processor_vcpus` and `memtotal_mb` facts rather
than measure the controller. These playbooks start with `gather_facts: false`,
so each needs its own `setup` with the hardware subset.
"""

import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

FAILOVER_PLAYBOOKS = PROJECT_ROOT / "playbooks" / "failover"


def _gathers_hardware(play: dict) -> bool:
    for task in play.get("pre_tasks") or []:
        setup = task.get("ansible.builtin.setup")
        if isinstance(setup, dict) and "hardware" in (setup.get("gather_subset") or []):
            return True
    return False


class TestFailoverPlaybooksGatherHardware(unittest.TestCase):
    def test_each_play_using_config_gathers_hardware_facts(self) -> None:
        playbooks = sorted(FAILOVER_PLAYBOOKS.glob("*.yml"))
        self.assertTrue(playbooks)
        for path in playbooks:
            if "lookup('config'" not in read_text(str(path)):
                continue
            for play in load_yaml_any(str(path)):
                with self.subTest(playbook=path.name, play=play.get("name")):
                    self.assertTrue(_gathers_hardware(play))


if __name__ == "__main__":
    unittest.main()
