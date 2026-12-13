from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/svc-net-tor"
DOCKERFILE = ROLE / "files/Dockerfile"
COMPOSE = ROLE / ROLE_FILE_TEMPL_COMPOSE
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
_BUILD_ARG = re.compile(r'^\s+(TOR_\w+):\s+"\{\{ (\w+) \}\}"$', re.MULTILINE)
_DOCKER_ARG = re.compile(r"^ARG (\w+)$", re.MULTILINE)


class TestChutneyClusterNet(unittest.TestCase):
    def test_the_compose_build_passes_exactly_the_args_the_image_declares(
        self,
    ) -> None:
        passed = dict(_BUILD_ARG.findall(read_text(str(COMPOSE))))
        self.assertEqual(
            set(passed), set(_DOCKER_ARG.findall(read_text(str(DOCKERFILE))))
        )
        chutney = {arg: var for arg, var in passed.items() if "CHUTNEY" in arg}
        self.assertTrue(chutney)
        for arg, var in chutney.items():
            with self.subTest(arg=arg):
                self.assertEqual(var, arg)
                self.assertIn(var, VARS)


if __name__ == "__main__":
    unittest.main()
