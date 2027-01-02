# covers: roles/sys-svc-wazuh-agent/templates/ossec.conf.j2
from __future__ import annotations

import re
import unittest
import xml.etree.ElementTree as ET

from tests.utils.wazuh.relay import ROLE
from utils.cache.files import read_text
from utils.templating.jinja import render_strict

NAME, PART = "NAME_OF_THE_APPLICATION", "CONTAINER_PARTIAL_ORDINAL"
SETTINGS = {
    "DOCKER_LOG_JOURNAL_FIELD": NAME,
    "WAZUH_AGENT_APPLICATION": "web-app-wazuh",
    "WAZUH_AGENT_ENDPOINT": "node-1:1514",
    "WAZUH_AGENT_RELAY_SOCKET": "/run/relay.sock",
    "inventory_hostname": "node-2",
}


class TestOneSourceReadsEveryApplication(unittest.TestCase):
    def setUp(self) -> None:
        rendered = render_strict(
            read_text(str(ROLE / "templates/ossec.conf.j2")),
            variables=SETTINGS,
            var_name="ossec.conf",
            err_prefix="template",
        )
        self.config = ET.fromstring(rendered)  # noqa: S314 - parses the role's own template rendered from test values, no untrusted input
        (self.source,) = self.config.findall("localfile")

    def reads(self, **entry: str) -> bool:
        """
        Args:
            entry: the fields of a journal entry.

        Returns:
            Whether the agent reads it: every filter has to match, and a field
            that is missing matches only when the filter says so.
        """
        return all(
            bool(re.search(wanted.text, entry[wanted.get("field")]))
            if wanted.get("field") in entry
            else wanted.get("ignore_if_missing") == "yes"
            for wanted in self.source.findall("filter")
        )

    def test_a_role_nobody_told_wazuh_about_is_read(self) -> None:
        for role in ("web-app-fixture", "svc-db-fixture", "web-app-wazuh-two"):
            with self.subTest(role=role):
                self.assertTrue(self.reads(**{NAME: role}))

    def test_the_lines_of_wazuh_itself_stay_out(self) -> None:
        self.assertFalse(self.reads(**{NAME: "web-app-wazuh"}))

    def test_a_line_of_the_host_is_none_of_an_application(self) -> None:
        self.assertFalse(self.reads(MESSAGE="Accepted publickey for root"))

    def test_only_the_first_part_of_a_split_line_is_read(self) -> None:
        for ordinal, read in {"1": True, "2": False, "10": False, "11": False}.items():
            with self.subTest(ordinal=ordinal):
                entry = {NAME: "web-app-fixture", PART: ordinal}
                self.assertEqual(read, self.reads(**entry))

    def test_every_line_goes_to_the_redaction_service_first(self) -> None:
        targets = [target.text for target in self.source.findall("target")]
        sockets = {
            socket.findtext("name"): socket.findtext("location")
            for socket in self.config.findall("socket")
        }
        self.assertEqual(["relay"], targets)
        self.assertEqual({"relay": SETTINGS["WAZUH_AGENT_RELAY_SOCKET"]}, sockets)

    def test_no_second_source_goes_around_it(self) -> None:
        self.assertEqual("journald", self.source.findtext("log_format"))


if __name__ == "__main__":
    unittest.main()
