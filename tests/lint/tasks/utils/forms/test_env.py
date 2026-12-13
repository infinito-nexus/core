from __future__ import annotations

import json
import unittest

from ansible.parsing.dataloader import DataLoader

from utils.cache.files import PROJECT_ROOT

ENV = PROJECT_ROOT / "tasks" / "utils" / "forms" / "env.yml"
WHOLE_FILE_READERS = ("slurp", "fetch", "b64decode", "lookup('file'", 'lookup("file"')


def _block() -> dict:
    return DataLoader().load_from_file(str(ENV), trusted_as_template=True)[0]


def _tasks() -> list[dict]:
    return _block()["block"]


class TestTheEnvReadTakesOnlyTheManagedLines(unittest.TestCase):
    def test_no_task_reads_or_registers_the_whole_env_file(self) -> None:
        for task in _tasks():
            text = json.dumps(task)
            with self.subTest(task=task.get("name")):
                for reader in WHOLE_FILE_READERS:
                    self.assertNotIn(reader, text)


if __name__ == "__main__":
    unittest.main()
