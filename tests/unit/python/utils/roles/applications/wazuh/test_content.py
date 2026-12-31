# covers: utils/roles/applications/wazuh/content.py utils/roles/applications/wazuh/monitoring.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.roles.applications.wazuh.content import content_of

SHARED = "title: shared\ncategory: applications\ndescription: all\n"
RULE = "level: high\nmetadata:\n  title: One\n"


class TestContentOf(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles = Path(tmp.name) / "roles"
        self.write("web-app-wazuh", "integration.yml", SHARED)
        self.write("web-app-wazuh", "decoders/line.yml", "name: decoder/line/0\n")
        self.write("web-app-wazuh", "samples.yml", "- name: a line\n")

    def write(self, role: str, name: str, text: str) -> None:
        path = self.roles / role / "files/wazuh" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def content(self, *roles: str) -> list[dict]:
        return content_of(["web-app-wazuh", *roles], self.roles, "https://pages")

    def test_the_files_of_a_role_become_an_integration(self) -> None:
        self.assertEqual(
            [
                {
                    "category": "applications",
                    "metadata": {"title": "shared", "description": "all"},
                    "decoders": [{"name": "decoder/line/0"}],
                    "rules": [],
                    "monitors": [],
                    "samples": [{"name": "a line"}],
                }
            ],
            self.content("web-app-without-files"),
        )

    def test_a_rule_is_completed_with_what_every_rule_needs(self) -> None:
        self.write("web-app-chat", "rules/one.yml", RULE)
        self.write("web-app-chat", "runbooks/one.md", "# One\n")
        self.write("web-app-chat", "rules/two.yml", RULE)
        (found,) = self.content("web-app-chat")
        page = "https://pages/roles/web-app-chat/files/wazuh/runbooks/one.md"
        rule = {"level": "high", "status": "stable", "logsource": {"product": "shared"}}
        self.assertEqual(
            [
                {**rule, "metadata": {"title": "One", "documentation": page}},
                {**rule, "metadata": {"title": "One"}},
            ],
            found["rules"],
        )

    def test_rules_and_decoders_may_lie_in_folders(self) -> None:
        self.write("web-app-chat", "decoders/room/line.yml", "name: decoder/room/0\n")
        self.write("web-app-chat", "rules/room/one.yml", RULE)
        self.write("web-app-chat", "runbooks/room/one.md", "# One\n")
        (found,) = self.content("web-app-chat")
        self.assertIn({"name": "decoder/room/0"}, found["decoders"])
        self.assertEqual(
            "https://pages/roles/web-app-chat/files/wazuh/runbooks/room/one.md",
            found["rules"][0]["metadata"]["documentation"],
        )

    def test_a_role_without_an_integration_adds_to_the_shared_one(self) -> None:
        self.write("web-app-chat", "rules/one.yml", RULE)
        self.write("web-app-chat", "samples.yml", "- name: a chat\n")
        self.write("web-app-chat", "monitors.yml", "- name: many\n")
        (found,) = self.content("web-app-chat")
        self.assertEqual(1, len(found["rules"]))
        self.assertEqual([{"name": "many"}], found["monitors"])
        self.assertEqual(
            ["a chat", "a line"], [one["name"] for one in found["samples"]]
        )

    def test_roles_can_share_an_integration_of_their_own(self) -> None:
        for role in ("web-app-chat", "web-app-mail"):
            self.write(role, "integration.yml", SHARED.replace("shared", "social"))
            self.write(role, "rules/one.yml", RULE.replace("high", role))
        found = {
            one["metadata"]["title"]: one
            for one in self.content("web-app-mail", "web-app-chat")
        }
        self.assertEqual({"shared", "social"}, set(found))
        self.assertEqual(
            ["web-app-chat", "web-app-mail"],
            [rule["level"] for rule in found["social"]["rules"]],
        )

    def test_two_descriptions_of_one_integration_are_refused(self) -> None:
        self.write("web-app-chat", "integration.yml", SHARED.replace("all", "other"))
        with self.assertRaisesRegex(ValueError, "web-app.*shared"):
            self.content("web-app-chat")


if __name__ == "__main__":
    unittest.main()
