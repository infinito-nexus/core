# covers: ansible.cfg
from __future__ import annotations

import copy
import unittest
import unittest.mock as mock
from typing import Any

from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from plugins.lookup.crawlers import LookupModule
from tests.unit.python.utils.roles.applications.services.test_crawlers import (
    BLOCK,
    CHECK,
    SHARED,
)

DOMAINS = {
    "web-app-one": ["one.example", "one.onion"],
    "web-app-two": {"web": "two.example", "api": ["api.two.example"]},
    "web-app-three": "three.example",
}


def _application(entity: str, check: Any) -> dict[str, Any]:
    block = copy.deepcopy(BLOCK)
    block["check"]["enabled"] = check
    return {"services": {entity: {"crawlers": block}}}


class TestCrawlersLookup(unittest.TestCase):
    def setUp(self) -> None:
        self.applications = {
            "web-app-one": _application("one", "{{ switch }}"),
            "web-app-two": _application("two", True),
            "web-app-three": _application("three", False),
            "web-app-four": {"services": {"four": {}}},
            "sys-front-crawlers": {
                "services": {"crawlers": {"addresses": {}, **SHARED}}
            },
            "svc-prx-openresty": {
                "services": {"anubis": {"check": copy.deepcopy(CHECK)}}
            },
        }
        self.deployed = dict(self.applications)

    def _run(self, *terms: str, switch: bool = True) -> dict[str, Any]:
        variables = {"switch": switch}
        answers = {
            "applications": self.applications,
            "applications_current_play": self.deployed,
            "domains": DOMAINS,
        }
        loader = DataLoader()
        plugin = LookupModule(
            loader=loader, templar=Templar(loader=loader, variables=variables)
        )
        with mock.patch("plugins.lookup.crawlers.lookup_loader") as loaded:
            loaded.get.side_effect = lambda name, **_: mock.Mock(
                run=lambda *_args, **_kwargs: [answers[name]]
            )
            return plugin.run(list(terms), variables=variables)[0]

    def test_the_switch_of_an_application_is_rendered(self) -> None:
        for switch in (True, False):
            with self.subTest(switch=switch):
                rules = self._run("web-app-one", switch=switch)
                self.assertIs(rules["check"]["enabled"], switch)

    def test_an_application_without_the_block_is_not_protected(self) -> None:
        for application_id in ("web-app-four", "web-app-unknown"):
            with self.subTest(application_id):
                self.assertEqual(
                    self._run(application_id), {"app": application_id, "active": False}
                )

    def test_the_host_lists_every_domain_behind_the_check_page(self) -> None:
        self.assertEqual(
            self._run(),
            {
                "check": True,
                "check_domains": [
                    "api.two.example",
                    "one.example",
                    "one.onion",
                    "two.example",
                ],
            },
        )

    def test_an_application_that_is_not_deployed_starts_no_check_page(self) -> None:
        self.deployed = {
            name: self.applications[name] for name in ("web-app-three", "web-app-four")
        }
        self.assertEqual(self._run(), {"check": False, "check_domains": []})

    def test_a_faulty_block_stops_the_play_and_names_the_application(self) -> None:
        del self.applications["web-app-two"]["services"]["two"]["crawlers"]["ways"]
        with self.assertRaisesRegex(AnsibleError, r"web-app-two.*ways"):
            self._run("web-app-two")

    def test_more_than_one_application_is_refused(self) -> None:
        for terms in (("web-app-one", "web-app-two"), (" ",)):
            with self.subTest(terms), self.assertRaises(AnsibleError):
                self._run(*terms)


if __name__ == "__main__":
    unittest.main()
