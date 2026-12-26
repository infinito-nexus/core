# covers: ansible.cfg default.env
from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from ansible.errors import AnsibleError

from plugins.lookup import vhost_applications as plugin
from utils.domains.default_primary import default_domain_primary

PRIMARY = default_domain_primary()
ONION = "a" * 56 + ".onion"
WIKI = "web-app-mediawiki"
DOMAINS = {
    "web-app-bluesky": {
        "api": f"api.{PRIMARY}",
        "web": f"web.{PRIMARY}",
        "web_onion": f"web.{ONION}",
    },
    WIKI: [f"wiki.{PRIMARY}", f"wiki.{ONION}"],
    "web-app-seaweedfs": f"s3.{PRIMARY}",
}


def table(*names: str, **options) -> dict[str, str]:
    """Return the table for ``DOMAINS`` and further vhost names.

    Args:
        names: further vhost names.
        options: ``applications``, ``redirects`` and ``served``, empty by default.
    """
    return plugin.vhost_applications(
        DOMAINS,
        names,
        **{"applications": {}, "redirects": {}, "served": {}, **options},
    )


class TestVhostApplications(unittest.TestCase):
    def test_every_domain_of_every_shape_and_network_is_listed(self) -> None:
        self.assertEqual(
            table(),
            {
                f"api.{PRIMARY}": "web-app-bluesky",
                f"web.{PRIMARY}": "web-app-bluesky",
                f"web.{ONION}": "web-app-bluesky",
                f"wiki.{PRIMARY}": WIKI,
                f"wiki.{ONION}": WIKI,
                f"s3.{PRIMARY}": "web-app-seaweedfs",
            },
        )

    def test_the_order_is_stable_so_an_unchanged_table_reloads_nothing(self) -> None:
        names = [f"www.wiki.{PRIMARY}", f"old.{PRIMARY}"]
        redirects = dict.fromkeys(names, f"wiki.{PRIMARY}")
        found = table(*names, redirects=redirects)
        self.assertEqual(list(found), sorted(found))
        self.assertEqual(
            list(found), list(table(*reversed(names), redirects=redirects))
        )

    def test_a_redirect_source_belongs_to_the_application_of_its_target(self) -> None:
        source = f"old-wiki.{PRIMARY}"
        self.assertEqual(
            table(source, redirects={source: f"wiki.{PRIMARY}"})[source], WIKI
        )

    def test_an_alias_of_an_application_belongs_to_it(self) -> None:
        alias = f"handbook.{PRIMARY}"
        applications = {WIKI: {"domains": {"aliases": [alias]}}}
        self.assertEqual(table(alias, applications=applications)[alias], WIKI)

    def test_a_served_name_belongs_to_the_application_that_serves_it(self) -> None:
        name = f"shop.{PRIMARY}"
        self.assertEqual(table(name, served={name: WIKI})[name], WIKI)

    def test_upper_case_names_match_what_nginx_compares(self) -> None:
        self.assertEqual(table(f"WIKI.{PRIMARY.upper()}"), table())

    def test_two_applications_that_claim_one_alias_fail(self) -> None:
        alias = f"handbook.{PRIMARY}"
        claim = {"domains": {"aliases": [alias]}}
        with self.assertRaisesRegex(AnsibleError, alias):
            table(alias, applications={WIKI: claim, "web-app-seaweedfs": claim})

    def test_a_name_without_an_application_is_left_out(self) -> None:
        self.assertNotIn(
            "elsewhere.example.org", table("elsewhere.example.org", f"wiki.{PRIMARY}")
        )


class TestLookup(unittest.TestCase):
    def run_lookup(self, terms: list[str], variables: dict) -> list[dict[str, str]]:
        answers = {"domains": DOMAINS, "applications": {}}
        with patch.object(
            plugin.lookup_loader,
            "get",
            side_effect=lambda name, **_: MagicMock(
                run=MagicMock(return_value=[answers[name]])
            ),
        ):
            return plugin.LookupModule().run(terms, variables=variables)

    def test_it_reads_the_redirects_of_the_play(self) -> None:
        source = f"old-wiki.{PRIMARY}"
        variables = {
            "CURRENT_PLAY_DOMAINS_ALL": [source],
            "CURRENT_PLAY_REDIRECT_DOMAINS": [
                {"source": source, "target": f"wiki.{PRIMARY}"}
            ],
        }
        (found,) = self.run_lookup([], variables)
        self.assertEqual(found[source], WIKI)

    def test_it_works_before_the_constructor_has_set_the_play_domains(self) -> None:
        self.assertEqual(self.run_lookup([], {}), [table()])

    def test_it_refuses_a_term(self) -> None:
        with self.assertRaises(AnsibleError):
            self.run_lookup([WIKI], {})


if __name__ == "__main__":
    unittest.main()
