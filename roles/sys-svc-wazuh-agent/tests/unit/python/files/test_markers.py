# covers: roles/sys-svc-wazuh-agent/** roles/sys-ctl-hlth-wazuh-agent/files/python/script.py roles/web-app-wazuh/files/wazuh/** roles/svc-prx-openresty/meta/services.yml group_vars/all/22_logging.yml
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from tests.utils.wazuh.relay import (
    NOW,
    PROXY,
    ROLE,
    access,
    event,
    journal,
    load_relay,
    settings,
)
from utils import PROJECT_ROOT
from utils.cache.files import iter_project_files_with_content, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.content import FOLDER
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._scripts import load_script

relay = load_relay()
CHECKER = "sys-ctl-hlth-wazuh-agent"
CONTENT = PROJECT_ROOT / "roles" / WATCHER / FOLDER
ROUND = ROLE / "tasks/marker/prove.yml"
DECODER = CONTENT / "decoders/application.yml"
APPLICATION, HOST = "web-app-nextcloud", "node-1"
PREFIX = re.compile(r'wazuh_marker: "([\w-]+-)\{\{')
PLACES = tuple(
    str(place) for place in (ROLE, PROJECT_ROOT / "roles" / CHECKER, CONTENT)
)


def prefix() -> str:
    return PREFIX.search(read_text(str(ROUND)))[1]


class MarkerCase(unittest.TestCase):
    def setUp(self) -> None:
        self.mark = load_script(ROLE / "files/python/mark.py")
        self.marker = f"{prefix()}{'0123456789abcdef' * 2}"

    def payload(self, source: str, text: str, **profiles: str) -> bytes | None:
        chosen = relay.Filter(settings(Path("/tmp"), **profiles))
        return chosen.payload(chosen.read(journal(source, text), NOW))


class TestAMarkerPassesTheRedactionService(MarkerCase, unittest.TestCase):
    def test_the_front_proxy_may_send_its_own_marker(self) -> None:
        text = self.mark.FORM.format(self.marker)
        sent = event(self.payload(PROXY, text))
        self.assertEqual(text, sent["message"])
        self.assertEqual(PROXY, sent["infinito"]["application"])

    def test_a_private_application_may_send_its_marker_unchanged(self) -> None:
        text = self.mark.FORM.format(self.marker)
        sent = event(self.payload(APPLICATION, text))
        self.assertEqual(text, sent["message"])
        self.assertEqual(APPLICATION, sent["infinito"]["application"])

    def test_the_request_of_a_private_application_counts_as_a_probe(self) -> None:
        proxy = load_yaml_any(
            str(PROJECT_ROOT / "roles" / PROXY / ROLE_FILE_META_SERVICES)
        )
        path = f"/{self.mark.PROBED.format(self.marker)}"
        found = [
            name
            for name, given in proxy["openresty"]["request_classes"].items()
            if any(re.search(form, f"{path}?", re.IGNORECASE) for form in given)
        ]
        self.assertEqual(["probe"], found)
        text = access(APPLICATION, f"GET {path} HTTP/1.1", attack="probe")
        self.assertIn(self.marker, event(self.payload(PROXY, text))["message"])

    def test_the_request_of_an_open_application_keeps_the_marker(self) -> None:
        text = access(APPLICATION, f"GET /{self.marker} HTTP/1.1")
        sent = self.payload(PROXY, text, web_app_nextcloud="full")
        self.assertIn(self.marker, event(sent)["message"])

    def test_the_marker_of_the_check_from_outside_stays_whole(self) -> None:
        script = PROJECT_ROOT / "roles" / CHECKER / "files/python/script.py"
        text = f"{load_script(script).GREETING}{HOST}"
        sent = self.payload(CHECKER, text, sys_ctl_hlth_wazuh_agent="full")
        self.assertEqual(text, event(sent)["message"])

    def test_no_decoder_rule_or_setting_knows_a_marker(self) -> None:
        knows = [
            path
            for path, text in iter_project_files_with_content(exclude_tests=True)
            if path.startswith(PLACES) and prefix() in text
        ]
        self.assertEqual([str(ROUND)], knows)


class TestTheManagerUnderstandsTheRedactionService(MarkerCase, unittest.TestCase):
    def test_a_line_begins_as_the_decoder_expects_it(self) -> None:
        begin = json.loads(
            re.search(r"starts_with\(\$event\.original, (.*)\)$", self._check())[1]
        )
        for source, text in (
            (APPLICATION, self.mark.FORM.format(self.marker)),
            (PROXY, access(APPLICATION, "GET /.git/config HTTP/1.1", attack="probe")),
        ):
            with self.subTest(source=source):
                sent = self.payload(source, text).decode()
                self.assertTrue(sent.startswith(begin), sent)

    def _check(self) -> str:
        return load_yaml_any(str(DECODER))["check"]


if __name__ == "__main__":
    unittest.main()
