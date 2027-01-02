# covers: roles/web-app-pixelfed/meta/services.yml roles/web-app-pixelfed/files/wazuh/** roles/sys-svc-wazuh-agent/files/python/relay.py roles/sys-svc-wazuh-agent/meta/services.yml utils/roles/applications/wazuh/ruleset.py
from __future__ import annotations

import unittest
from pathlib import Path

from tests.utils.wazuh.relay import NOW, event, journal, load_relay, settings
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.content import FOLDER
from utils.roles.applications.wazuh.ruleset import watched_applications
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = "web-app-pixelfed"
ROLES_DIR = PROJECT_ROOT / "roles"


class TestTheRulesFindTheirLines(unittest.TestCase):
    def setUp(self) -> None:
        services = load_yaml_any(str(ROLES_DIR / ROLE / ROLE_FILE_META_SERVICES))
        (watched,) = watched_applications(
            [ROLE],
            lambda _role: services["pixelfed"].get("monitoring"),
            ROLES_DIR,
            "events",
            deployed=str,
            flavor_of=str,
        )
        profiles = {ROLE: watched["profile"]}
        self.filter = load_relay().Filter(settings(Path("/tmp"), **profiles))

    def test_every_line_a_rule_or_a_monitor_reads_leaves_the_host(self) -> None:
        samples = load_yaml_any(str(ROLES_DIR / ROLE / FOLDER / "samples.yml"))
        self.assertTrue([one for one in samples if one.get("rules")])
        for sample in samples:
            with self.subTest(sample=sample["name"]):
                text = sample["line"]["message"]
                sent = self.filter.payload(self.filter.read(journal(ROLE, text), NOW))
                self.assertIsNotNone(sent)
                self.assertEqual(text, event(sent)["message"])


if __name__ == "__main__":
    unittest.main()
