from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT

_WRITER = PROJECT_ROOT / "roles" / "sys-svc-container" / "tasks" / "daemon_config.yml"
_READ = "🔎 Read the docker daemon config already on this host"
_CARRY = "📦 Carry a data-root someone else already set"
_RENDER = "🧩 Render the container daemon config"


class TestDataRootCarry(unittest.TestCase):
    def test_the_writer_reads_the_data_root_before_it_renders(self) -> None:
        tasks = DataLoader().load_from_file(str(_WRITER), trusted_as_template=True)
        names = [task.get("name", "") for task in tasks or []]
        self.assertLess(names.index(_READ), names.index(_CARRY))
        self.assertLess(
            names.index(_CARRY),
            names.index(_RENDER),
            "daemon.json.j2 reads the data-root, so every path that includes "
            "daemon_config.yml, bare kata and agent-broker hosts too, must set it first",
        )


if __name__ == "__main__":
    unittest.main()
