from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

SERVICES = PROJECT_ROOT / "roles/svc-ai-ollama" / ROLE_FILE_META_SERVICES
FINITE = re.compile(r"^[1-9]\d*[smh]$")


class TestKeepAlive(unittest.TestCase):
    def test_an_idle_model_leaves_memory_by_default(self) -> None:
        self.assertRegex(
            load_yaml(SERVICES)["ollama"]["keep_alive"],
            FINITE,
            "a negative or unitless zero value keeps a model resident for good "
            "or unloads it after every answer",
        )


if __name__ == "__main__":
    unittest.main()
