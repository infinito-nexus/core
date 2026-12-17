# covers: ansible.cfg default.env meta/categories.yml roles/**
from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from plugins.lookup.current_play_redirect_domains import LookupModule
from utils.cache.applications import get_application_defaults
from utils.domains.default_primary import default_domain_primary

DOMAIN = default_domain_primary()


class _DummyTemplar:
    def __init__(self, available_variables=None):
        self.available_variables = available_variables or {}


class CurrentPlayRedirectDomainsLookupTests(unittest.TestCase):
    def _make_lookup(self, variables=None):
        lm = LookupModule()
        lm._templar = _DummyTemplar(variables or {})
        lm._loader = None
        return lm

    def _patch_lookups(
        self, *, deployed=None, current_play_apps=None, siblings=None, redirects=None
    ):
        def _config(terms, variables=None):
            if terms == ["web-opt-rdr-domains", "services.rdr-domains.redirects"]:
                return [[] if redirects is None else redirects]
            return [None]

        def _get(name, *args, **kwargs):
            plugin = MagicMock()
            if name == "deployment":
                plugin.run.return_value = [{"deployed": list(deployed or [])}]
            elif name == "applications_current_play":
                plugin.run.return_value = [current_play_apps or {}]
            elif name == "network_siblings":
                plugin.run.side_effect = lambda terms, **_kw: [
                    (siblings or {}).get(terms[0], [terms[0]])
                ]
            elif name == "config":
                plugin.run.side_effect = _config
            else:
                plugin.run.return_value = [None]
            return plugin

        return patch(
            "plugins.lookup.current_play_redirect_domains.lookup_loader.get",
            side_effect=_get,
        )

    def test_empty_inputs_returns_empty_list(self):
        lm = self._make_lookup()
        with self._patch_lookups(deployed=[], current_play_apps={}):
            result = lm.run(terms=[], variables={})[0]
        self.assertEqual(result, [])

    def test_configured_redirects_preserved(self):
        lm = self._make_lookup()
        redirects = [{"source": "old.example.com", "target": "new.example.com"}]
        with self._patch_lookups(
            deployed=[], current_play_apps={}, redirects=redirects
        ):
            result = lm.run(terms=[], variables={})[0]
        self.assertEqual(
            result,
            [{"source": "old.example.com", "target": "new.example.com"}],
        )

    def test_configured_wildcard_keeps_its_keep_path_flag(self):
        lm = self._make_lookup()
        redirects = [
            {"source": "*.old.example", "target": "new.example", "keep_path": False},
        ]
        with self._patch_lookups(
            deployed=[], current_play_apps={}, redirects=redirects
        ):
            result = lm.run(terms=[], variables={})[0]
        self.assertEqual(
            result,
            [{"source": "*.old.example", "target": "new.example", "keep_path": False}],
        )

    def test_configured_values_are_templated(self):
        class _ResolvingTemplar:
            def __init__(self, mapping):
                self._mapping = mapping
                self.available_variables = {}

            def template(self, value):
                return self._mapping.get(value, value)

        lm = LookupModule()
        lm._templar = _ResolvingTemplar(
            {
                "*.{{ OLD_DOMAIN }}": "*.old.example",
                "{{ DOMAIN_PRIMARY }}": "new.example",
            }
        )
        lm._loader = None
        redirects = [
            {"source": "*.{{ OLD_DOMAIN }}", "target": "{{ DOMAIN_PRIMARY }}"},
        ]
        with self._patch_lookups(
            deployed=[], current_play_apps={}, redirects=redirects
        ):
            result = lm.run(terms=[], variables={})[0]
        self.assertEqual(result, [{"source": "*.old.example", "target": "new.example"}])

    def test_primary_redirect_appended_when_both_domains_set(self):
        lm = self._make_lookup()
        variables = {
            "DOMAIN_PRIMARY": DOMAIN,
            "DOMAIN_HOMEPAGE": "infinito.nexus",
        }
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertIn(
            {"source": DOMAIN, "target": "infinito.nexus"},
            result,
        )

    def test_primary_redirect_appended_even_when_rdr_domains_not_in_deployed(self):
        lm = self._make_lookup()
        variables = {
            "DOMAIN_PRIMARY": DOMAIN,
            "DOMAIN_HOMEPAGE": "infinito.nexus",
        }
        with self._patch_lookups(deployed=["web-opt-rdr-www"], current_play_apps={}):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(
            result,
            [{"source": DOMAIN, "target": "infinito.nexus"}],
        )

    def test_primary_redirect_absent_when_primary_equals_homepage(self):
        lm = self._make_lookup()
        variables = {
            "DOMAIN_PRIMARY": DOMAIN,
            "DOMAIN_HOMEPAGE": DOMAIN,
        }
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(result, [])

    def test_primary_redirect_absent_when_domain_homepage_missing(self):
        lm = self._make_lookup()
        variables = {"DOMAIN_PRIMARY": DOMAIN}
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(result, [])

    def test_per_app_domain_mappings_included(self):
        lm = self._make_lookup()
        apps = {
            "web-app-foo": {
                "domains": {
                    "canonical": ["foo.example.com"],
                    "aliases": ["alt-foo.example.com"],
                }
            }
        }
        variables = {
            "DOMAIN_PRIMARY": "example.com",
            "AUTO_BUILD_ALIASES": False,
        }
        with self._patch_lookups(deployed=[], current_play_apps=apps):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertIn(
            {"source": "alt-foo.example.com", "target": "foo.example.com"},
            result,
        )

    def test_auto_alias_built_from_the_merged_role_domains(self):
        lm = self._make_lookup()
        apps = {"web-app-keycloak": get_application_defaults()["web-app-keycloak"]}
        variables = {"DOMAIN_PRIMARY": "example.org", "AUTO_BUILD_ALIASES": True}
        with self._patch_lookups(deployed=[], current_play_apps=apps):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertIn(
            {"source": "keycloak.example.org", "target": "auth.example.org"},
            result,
        )

    def test_configured_redirect_overrides_per_app_mapping_on_same_source(self):
        lm = self._make_lookup()
        apps = {
            "web-app-foo": {
                "domains": {
                    "canonical": ["foo.example.com"],
                    "aliases": ["alt.example.com"],
                }
            }
        }
        variables = {"DOMAIN_PRIMARY": "example.com", "AUTO_BUILD_ALIASES": False}
        redirects = [{"source": "alt.example.com", "target": "OVERRIDE.example.com"}]
        with self._patch_lookups(
            deployed=[], current_play_apps=apps, redirects=redirects
        ):
            result = lm.run(terms=[], variables=variables)[0]
        for entry in result:
            if entry["source"] == "alt.example.com":
                self.assertEqual(entry["target"], "OVERRIDE.example.com")
                break
        else:
            self.fail("expected entry with source alt.example.com")

    def test_combined_configured_primary_and_per_app(self):
        lm = self._make_lookup()
        apps = {
            "web-app-foo": {
                "domains": {
                    "canonical": ["foo.example.com"],
                    "aliases": ["alt-foo.example.com"],
                }
            }
        }
        variables = {
            "DOMAIN_PRIMARY": DOMAIN,
            "DOMAIN_HOMEPAGE": "infinito.nexus",
            "AUTO_BUILD_ALIASES": False,
        }
        redirects = [{"source": "legacy.example.com", "target": "current.example.com"}]
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"],
            current_play_apps=apps,
            redirects=redirects,
        ):
            result = lm.run(terms=[], variables=variables)[0]
        sources = {entry["source"]: entry["target"] for entry in result}
        self.assertEqual(sources.get("legacy.example.com"), "current.example.com")
        self.assertEqual(sources.get(DOMAIN), "infinito.nexus")
        self.assertEqual(sources.get("alt-foo.example.com"), "foo.example.com")

    def test_non_list_configured_redirects_treated_as_empty(self):
        lm = self._make_lookup()
        with self._patch_lookups(
            deployed=[], current_play_apps={}, redirects="not-a-list"
        ):
            result = lm.run(terms=[], variables={})[0]
        self.assertEqual(result, [])

    def test_the_inventory_variable_is_no_longer_read(self):
        lm = self._make_lookup()
        variables = {
            "redirect_domain_mappings": [
                {"source": "old.example.com", "target": "new.example.com"},
            ],
        }
        with self._patch_lookups(deployed=[], current_play_apps={}):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(result, [])

    def test_non_mapping_applications_current_play_skipped(self):
        lm = self._make_lookup()
        variables = {
            "DOMAIN_PRIMARY": DOMAIN,
            "DOMAIN_HOMEPAGE": "infinito.nexus",
        }
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps=["not", "a", "dict"]
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(
            result,
            [{"source": DOMAIN, "target": "infinito.nexus"}],
        )

    def test_jinja_tagged_domain_primary_is_templated(self):
        class _ResolvingTemplar:
            def __init__(self, mapping):
                self._mapping = mapping
                self.available_variables = {}
                self.calls = []

            def template(self, value):
                self.calls.append(value)
                return self._mapping.get(value, value)

        lm = LookupModule()
        lm._templar = _ResolvingTemplar(
            {
                "{{ lookup('env','INFINITO_DOMAIN') }}": DOMAIN,
                "{{ lookup('domain','web-app-dashboard') }}": "infinito.nexus",
            }
        )
        lm._loader = None
        variables = {
            "DOMAIN_PRIMARY": "{{ lookup('env','INFINITO_DOMAIN') }}",
            "DOMAIN_HOMEPAGE": "{{ lookup('domain','web-app-dashboard') }}",
        }
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]

        self.assertEqual(
            result,
            [{"source": DOMAIN, "target": "infinito.nexus"}],
        )
        self.assertIn(
            "{{ lookup('env','INFINITO_DOMAIN') }}",
            lm._templar.calls,
        )

    def _onion_variables(self, **overrides):
        variables = {
            "DOMAIN_PRIMARY": DOMAIN,
            "DOMAIN_HOMEPAGE": "dashboard.abcdefonion.onion",
            "group_names": ["svc-net-tor", "web-app-dashboard"],
            "applications": {
                "svc-net-tor": {
                    "services": {"tor": {"node": "abcdefonion.onion"}},
                },
            },
        }
        variables.update(overrides)
        return variables

    def test_onion_node_adds_onion_apex_alongside_clearnet(self):
        lm = self._make_lookup()
        variables = self._onion_variables()
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(
            result,
            [
                {
                    "source": DOMAIN,
                    "target": "dashboard.abcdefonion.onion",
                },
                {
                    "source": "abcdefonion.onion",
                    "target": "dashboard.abcdefonion.onion",
                },
            ],
        )

    def test_onion_apex_kept_for_a_clearnet_homepage_the_template_maps_to_its_sibling(
        self,
    ):
        lm = self._make_lookup()
        variables = self._onion_variables(DOMAIN_HOMEPAGE=f"dashboard.{DOMAIN}")
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"],
            current_play_apps={},
            siblings={
                f"dashboard.{DOMAIN}": [
                    f"dashboard.{DOMAIN}",
                    "dashboard.abcdefonion.onion",
                ]
            },
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertIn(
            {"source": "abcdefonion.onion", "target": f"dashboard.{DOMAIN}"},
            result,
        )

    def test_onion_apex_absent_for_a_clearnet_homepage_without_an_onion_sibling(self):
        lm = self._make_lookup()
        variables = self._onion_variables(DOMAIN_HOMEPAGE=f"dashboard.{DOMAIN}")
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertNotIn("abcdefonion.onion", [m["source"] for m in result])

    def test_onion_apex_absent_without_svc_net_tor_group(self):
        lm = self._make_lookup()
        variables = self._onion_variables(group_names=["web-app-dashboard"])
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(
            result,
            [
                {
                    "source": DOMAIN,
                    "target": "dashboard.abcdefonion.onion",
                },
            ],
        )

    def test_onion_apex_absent_when_node_onion_empty(self):
        lm = self._make_lookup()
        variables = self._onion_variables(
            applications={"svc-net-tor": {"services": {"tor": {"node": ""}}}},
        )
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(
            result,
            [
                {
                    "source": DOMAIN,
                    "target": "dashboard.abcdefonion.onion",
                },
            ],
        )

    def test_onion_apex_absent_when_rdr_domains_not_deployed(self):
        lm = self._make_lookup()
        variables = self._onion_variables()
        with self._patch_lookups(deployed=["web-opt-rdr-www"], current_play_apps={}):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(
            result,
            [{"source": DOMAIN, "target": "dashboard.abcdefonion.onion"}],
        )

    def test_multi_node_keeps_the_clearnet_apex_without_rdr_domains_deployed(self):
        lm = self._make_lookup()
        variables = self._onion_variables(
            NETWORK_MODE="multi", DOMAIN_HOMEPAGE="infinito.nexus"
        )
        with self._patch_lookups(deployed=["web-opt-rdr-www"], current_play_apps={}):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(result, [{"source": DOMAIN, "target": "infinito.nexus"}])

    def test_tor_only_node_drops_both_apex_entries_without_rdr_domains_deployed(self):
        lm = self._make_lookup()
        variables = self._onion_variables(NETWORK_MODE="tor")
        with self._patch_lookups(deployed=["web-opt-rdr-www"], current_play_apps={}):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(result, [])

    def test_onion_apex_skipped_when_equal_to_homepage(self):
        lm = self._make_lookup()
        variables = self._onion_variables(
            DOMAIN_HOMEPAGE="abcdefonion.onion",
        )
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(
            result,
            [{"source": DOMAIN, "target": "abcdefonion.onion"}],
        )

    def test_onion_apex_absent_when_homepage_is_clearnet(self):
        lm = self._make_lookup()
        variables = self._onion_variables(
            DOMAIN_HOMEPAGE="infinito.nexus",
            group_names=["svc-net-tor"],
        )
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(
            result,
            [{"source": DOMAIN, "target": "infinito.nexus"}],
        )

    def test_onion_apex_node_value_templated(self):
        class _ResolvingTemplar:
            def __init__(self, mapping):
                self._mapping = mapping
                self.available_variables = {}

            def template(self, value):
                return self._mapping.get(value, value)

        lm = LookupModule()
        lm._templar = _ResolvingTemplar({"{{ tor_node_onion }}": "abcdefonion.onion"})
        lm._loader = None
        variables = self._onion_variables(
            applications={
                "svc-net-tor": {
                    "services": {"tor": {"node": "{{ tor_node_onion }}"}},
                },
            },
        )
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertIn(
            {"source": "abcdefonion.onion", "target": "dashboard.abcdefonion.onion"},
            result,
        )

    def test_templar_failure_falls_back_to_raw_value(self):
        class _FailingTemplar:
            def __init__(self):
                self.available_variables = {}

            def template(self, value):
                raise RuntimeError("templar unavailable")

        lm = LookupModule()
        lm._templar = _FailingTemplar()
        lm._loader = None
        variables = {
            "DOMAIN_PRIMARY": DOMAIN,
            "DOMAIN_HOMEPAGE": "infinito.nexus",
        }
        with self._patch_lookups(
            deployed=["web-opt-rdr-domains"], current_play_apps={}
        ):
            result = lm.run(terms=[], variables=variables)[0]
        self.assertEqual(
            result,
            [{"source": DOMAIN, "target": "infinito.nexus"}],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
