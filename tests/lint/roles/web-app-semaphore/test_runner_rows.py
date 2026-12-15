from __future__ import annotations

import unittest
from pathlib import PurePosixPath

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
RUNNER_SERVICE_REF = "{{ SEMAPHORE_RUNNER_SERVICE }}"


class TestRunnerRows(unittest.TestCase):
    def setUp(self):
        self.vars = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
        self.services = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
        self.volumes = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_VOLUMES)))
        self.runners = self.vars["SEMAPHORE_PLATFORM_RUNNERS"]

    def test_each_platform_runner_has_its_own_container_and_token_file(self):
        services = [
            r["service"].replace(
                RUNNER_SERVICE_REF, self.vars["SEMAPHORE_RUNNER_SERVICE"]
            )
            for r in self.runners
        ]
        names = [self.services[s]["name"] for s in services]
        tokens = [
            PurePosixPath(r["token_file_host"].split("'")[-2]).name
            for r in self.runners
        ]
        sources = [self.volumes[r["volume"]]["source"] for r in self.runners]
        credentials = [
            r["token"].split("credentials.")[1].split("'")[0] for r in self.runners
        ]
        for values in (services, names, tokens, credentials):
            self.assertEqual(len(set(values)), len(self.runners), values)
        for token, source in zip(tokens, sources, strict=True):
            self.assertIn(f"'{token}'", source)


class TestPoolRunnerRows(unittest.TestCase):
    def setUp(self):
        self.vars = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))

    def test_the_pool_tag_and_project_are_their_own(self):
        tags = self.vars["SEMAPHORE_PLATFORM_RUNNER_TAGS"]
        self.assertEqual(len(set(tags.values())), len(tags))


if __name__ == "__main__":
    unittest.main()
