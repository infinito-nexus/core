from __future__ import annotations

import unittest

from ansible.errors import AnsibleError

from plugins.lookup.container_logging import LookupModule
from utils.cache.yaml import load_yaml_str


class _Templar:
    def template(self, value):
        return value


def _lookup():
    lookup = LookupModule()
    lookup._templar = _Templar()
    lookup._loader = None
    return lookup


class TestContainerLoggingLookup(unittest.TestCase):
    def test_every_service_logs_its_application_id_as_tag_and_label(self):
        block = _lookup().run([], variables={"application_id": "web-app-pixelfed"})[0]
        self.assertEqual(
            load_yaml_str(block),
            {
                "logging": {
                    "driver": "journald",
                    "options": {
                        "tag": "web-app-pixelfed",
                        "labels": "DOCKER_LOG_LABEL",
                    },
                },
                "labels": {"DOCKER_LOG_LABEL": "web-app-pixelfed"},
            },
        )

    def test_the_block_does_not_depend_on_the_wazuh_opt_in(self):
        lookup = _lookup()
        self.assertEqual(
            lookup.run([], variables={"application_id": "web-app-matomo"}),
            lookup.run(
                [],
                variables={
                    "application_id": "web-app-matomo",
                    "applications": {
                        "web-app-matomo": {"services": {"wazuh": {"enabled": False}}}
                    },
                },
            ),
        )

    def test_the_daemon_default_logs_the_same_label(self):
        self.assertEqual(
            _lookup().run(["daemon"]),
            [{"tag": "{{.Name}}", "labels": "DOCKER_LOG_LABEL"}],
        )

    def test_an_unknown_term_fails(self):
        with self.assertRaises(AnsibleError):
            _lookup().run(["compose"])


if __name__ == "__main__":
    unittest.main()
