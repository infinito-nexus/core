# covers: roles/svc-ctl-hlth-webserver/** tests/unit/*/roles/svc-ctl-hlth-webserver/** utils/** group_vars/** plugins/** library/** templates/** roles/**
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.domains.default_primary import default_domain_primary

DOMAIN = default_domain_primary()


def load_module_from_path(mod_name: str, path: str):
    """Dynamically load a module from a filesystem path."""
    spec = importlib.util.spec_from_file_location(mod_name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[attr-defined]
    return module


class TestWebHealthExpectationsFilter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from . import PROJECT_ROOT

        cls.ROOT = str(PROJECT_ROOT)
        cls.module_path = str(
            PROJECT_ROOT
            / "roles"
            / "svc-ctl-hlth-webserver"
            / "filter_plugins"
            / "web_health_expectations.py"
        )
        if not Path(cls.module_path).is_file():
            raise FileNotFoundError(
                f"Cannot find web_health_expectations.py at {cls.module_path}"
            )

        cls.mod = load_module_from_path("web_health_expectations", cls.module_path)

    def setUp(self):
        self.get_patch = patch.object(self.mod, "get")
        self.mock_get = self.get_patch.start()

    def tearDown(self):
        self.get_patch.stop()

    def _configure_returns(self, mapping):
        """
        Provide a dict keyed by (app_id, key) -> value.
        get(...) will return mapping.get((app_id, key), default)
        """

        def side_effect(applications, app_id, key, strict=False, default=None):
            return mapping.get((app_id, key), default)

        self.mock_get.side_effect = side_effect

    # ------------ Required selection --------------

    def test_raises_when_group_names_missing(self):
        apps = {"app-a": {}}
        with self.assertRaises(ValueError):
            self.mod.web_health_expectations(apps, group_names=None)

    def test_raises_when_group_names_empty_variants(self):
        apps = {"app-a": {}}
        with self.assertRaises(ValueError):
            self.mod.web_health_expectations(apps, group_names=[])
        with self.assertRaises(ValueError):
            self.mod.web_health_expectations(apps, group_names="")
        with self.assertRaises(ValueError):
            self.mod.web_health_expectations(apps, group_names=" ,  ")

    # ---- Non-mapping apps short-circuit (but group_names still required) ----

    def test_non_mapping_returns_empty_dict(self):
        expectations = self.mod.web_health_expectations(
            applications=["not", "a", "mapping"], group_names=["any"]
        )
        self.assertEqual(expectations, {})

    # ------------ Flat canonical -----------------

    def test_flat_canonical_with_default_status(self):
        apps = {"app-a": {}}
        self._configure_returns(
            {
                ("app-a", "domains.canonical"): ["a.example.org"],
                ("app-a", "domains.aliases"): [],
                ("app-a", "server.status_codes"): {"default": 405},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-a"])
        self.assertEqual(out["a.example.org"], [405])

    def test_flat_canonical_invalid_default_falls_back_to_default_ok(self):
        apps = {"app-x": {}}
        self._configure_returns(
            {
                ("app-x", "domains.canonical"): ["x.example.org"],
                ("app-x", "domains.aliases"): [],
                ("app-x", "server.status_codes"): {"default": 700},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-x"])
        self.assertEqual(out["x.example.org"], [200, 302, 301])

    # ------------ Keyed canonical ----------------

    def test_keyed_canonical_with_per_key_overrides_and_default(self):
        apps = {"app-d": {}}
        self._configure_returns(
            {
                ("app-d", "domains.canonical"): {
                    "api": "api.d.example.org",
                    "web": "web.d.example.org",
                    "view": ["v1.d.example.org", "v2.d.example.org"],
                },
                ("app-d", "domains.aliases"): ["alias.d.example.org"],
                ("app-d", "server.status_codes"): {"api": 404, "default": 405},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-d"])

        self.assertEqual(out["api.d.example.org"], [404])  # per-key override wins
        self.assertEqual(out["web.d.example.org"], [405])  # default used
        self.assertEqual(out["v1.d.example.org"], [405])  # default used
        self.assertEqual(out["v2.d.example.org"], [405])  # default used
        self.assertEqual(out["alias.d.example.org"], [301])  # aliases always redirect

    def test_disabled_service_domains_are_suppressed(self):
        apps = {"app-s": {}}
        self._configure_returns(
            {
                ("app-s", "domains.canonical"): {
                    "api": "api.s.example.org",
                    "filer": "filer.s.example.org",
                    "master": "master.s.example.org",
                },
                ("app-s", "services"): {
                    "frontend": {
                        "enabled": False,
                        "domains": ["filer", "master"],
                    },
                },
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-s"])

        self.assertIn("api.s.example.org", out)
        self.assertNotIn("filer.s.example.org", out)
        self.assertNotIn("master.s.example.org", out)

    def test_enabled_service_domains_are_kept(self):
        apps = {"app-s": {}}
        self._configure_returns(
            {
                ("app-s", "domains.canonical"): {
                    "api": "api.s.example.org",
                    "filer": "filer.s.example.org",
                },
                ("app-s", "services"): {
                    "frontend": {
                        "enabled": True,
                        "domains": ["filer"],
                    },
                },
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-s"])

        self.assertIn("api.s.example.org", out)
        self.assertIn("filer.s.example.org", out)

    def test_shared_service_domains_are_suppressed(self):
        apps = {"app-s": {}}
        self._configure_returns(
            {
                ("app-s", "domains.canonical"): {
                    "api": "api.s.example.org",
                    "meet": "meet.s.example.org",
                },
                ("app-s", "services"): {
                    "meet": {
                        "enabled": True,
                        "shared": True,
                        "domains": ["meet"],
                    },
                },
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-s"])

        self.assertIn("api.s.example.org", out)
        self.assertNotIn("meet.s.example.org", out)

    def test_keyed_canonical_invalid_key_and_default_falls_back(self):
        apps = {"app-y": {}}
        self._configure_returns(
            {
                ("app-y", "domains.canonical"): {"web": ["y.example.org"]},
                ("app-y", "domains.aliases"): [],
                ("app-y", "server.status_codes"): {"web": 999},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-y"])
        self.assertEqual(out["y.example.org"], [200, 302, 301])

    # ------------ Selection by group_names -------

    def test_selection_by_group_names_list(self):
        apps = {"app-a": {}, "app-b": {}, "app-c": {}}
        self._configure_returns(
            {
                ("app-a", "domains.canonical"): ["a.example.org"],
                ("app-a", "domains.aliases"): [],
                ("app-a", "server.status_codes"): {"default": 200},
                ("app-b", "domains.canonical"): ["b.example.org"],
                ("app-b", "domains.aliases"): [],
                ("app-b", "server.status_codes"): {"default": 405},
                ("app-c", "domains.canonical"): ["c.example.org"],
                ("app-c", "domains.aliases"): ["alias.c.example.org"],
                ("app-c", "server.status_codes"): {},
            }
        )

        out = self.mod.web_health_expectations(apps, group_names=["app-a", "app-c"])
        self.assertIn("a.example.org", out)
        self.assertIn("c.example.org", out)
        self.assertIn("alias.c.example.org", out)
        self.assertNotIn("b.example.org", out)

    def test_selection_by_group_names_string(self):
        apps = {"app-a": {}, "app-b": {}}
        self._configure_returns(
            {
                ("app-a", "domains.canonical"): ["a.example.org"],
                ("app-a", "domains.aliases"): [],
                ("app-a", "server.status_codes"): {"default": 200},
                ("app-b", "domains.canonical"): ["b.example.org"],
                ("app-b", "domains.aliases"): [],
                ("app-b", "server.status_codes"): {"default": 405},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names="app-a, app-c ")
        self.assertIn("a.example.org", out)
        self.assertNotIn("b.example.org", out)

    # ------------ Aliases & filtering ------------

    def test_aliases_are_always_301(self):
        apps = {"app-f": {}}
        self._configure_returns(
            {
                ("app-f", "domains.canonical"): ["f.example.org"],
                ("app-f", "domains.aliases"): [
                    "alias1.example.org",
                    "alias2.example.org",
                ],
                ("app-f", "server.status_codes"): {"default": 200},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-f"])
        self.assertEqual(out["alias1.example.org"], [301])
        self.assertEqual(out["alias2.example.org"], [301])
        self.assertEqual(out["f.example.org"], [200])

    def test_non_string_entries_in_lists_are_dropped(self):
        apps = {"app-g": {}}
        self._configure_returns(
            {
                ("app-g", "domains.canonical"): [
                    "ok.g.example.org",
                    None,
                    123,
                    {"x": "y"},
                ],
                ("app-g", "domains.aliases"): [
                    {"bad": "obj"},
                    "alias.g.example.org",
                    None,
                ],
                ("app-g", "server.status_codes"): {},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-g"])
        self.assertIn("ok.g.example.org", out)
        self.assertEqual(out["alias.g.example.org"], [301])
        self.assertNotIn(123, out)

    # ------------ WWW mapping (flag) --------------

    def test_www_mapping_is_added_and_forced_to_301_when_enabled(self):
        apps = {"app-h": {}}
        self._configure_returns(
            {
                ("app-h", "domains.canonical"): [
                    "h.example.org",
                    "www.keep301.example.org",
                ],
                ("app-h", "domains.aliases"): ["alias.h.example.org"],
                ("app-h", "server.status_codes"): {"default": 405},
            }
        )
        out = self.mod.web_health_expectations(
            apps, group_names=["app-h"], www_enabled=True
        )

        self.assertEqual(out["h.example.org"], [405])
        self.assertEqual(out["alias.h.example.org"], [301])

        self.assertEqual(out["www.h.example.org"], [301])
        self.assertEqual(out["www.alias.h.example.org"], [301])

        self.assertEqual(out["www.keep301.example.org"], [301])

    def test_no_www_mapping_when_disabled(self):
        apps = {"app-i": {}}
        self._configure_returns(
            {
                ("app-i", "domains.canonical"): ["i.example.org"],
                ("app-i", "domains.aliases"): [],
                ("app-i", "server.status_codes"): {"default": 200},
            }
        )
        out = self.mod.web_health_expectations(
            apps, group_names=["app-i"], www_enabled=False
        )
        self.assertIn("i.example.org", out)
        self.assertNotIn("www.i.example.org", out)

    # ------------ redirect_maps -------------------

    def test_redirect_maps_sources_are_included_as_301(self):
        apps = {}
        out = self.mod.web_health_expectations(
            apps,
            group_names=["any"],
            redirect_maps=[{"source": "mail.example.org"}, "legacy.example.org"],
        )
        self.assertEqual(out["mail.example.org"], [301])
        self.assertEqual(out["legacy.example.org"], [301])

    def test_redirect_maps_override_app_expectations(self):
        apps = {"conflict-app": {}}
        self._configure_returns(
            {
                ("conflict-app", "domains.canonical"): ["conflict.example.org"],
                ("conflict-app", "domains.aliases"): [],
                ("conflict-app", "server.status_codes"): {"default": 200},
            }
        )
        out = self.mod.web_health_expectations(
            apps,
            group_names=["conflict-app"],
            redirect_maps=[{"source": "conflict.example.org"}],
        )
        self.assertEqual(out["conflict.example.org"], [301])

    def test_redirect_maps_get_www_when_enabled(self):
        apps = {}
        out = self.mod.web_health_expectations(
            apps,
            group_names=["any"],
            www_enabled=True,
            redirect_maps=[{"source": "redir.example.org"}],
        )
        self.assertEqual(out["redir.example.org"], [301])
        self.assertEqual(out["www.redir.example.org"], [301])

    def test_redirect_maps_independent_of_group_filter(self):
        apps = {"ignored-app": {}}
        self._configure_returns(
            {
                ("ignored-app", "domains.canonical"): ["ignored.example.org"],
                ("ignored-app", "domains.aliases"): [],
                ("ignored-app", "server.status_codes"): {"default": 200},
            }
        )
        out = self.mod.web_health_expectations(
            apps,
            group_names=["some-other-app"],
            redirect_maps=[{"source": "manual.example.org"}],
        )
        self.assertNotIn("ignored.example.org", out)
        self.assertEqual(out["manual.example.org"], [301])

    # --------- NEW: status_codes list support ---------

    def test_flat_canonical_with_default_list(self):
        apps = {"app-l1": {}}
        self._configure_returns(
            {
                ("app-l1", "domains.canonical"): ["l1.example.org"],
                ("app-l1", "domains.aliases"): [],
                ("app-l1", "server.status_codes"): {"default": [204, "302", 301]},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l1"])
        self.assertEqual(out["l1.example.org"], [204, 302, 301])

    def test_keyed_canonical_with_list_and_default_list(self):
        apps = {"app-l2": {}}
        self._configure_returns(
            {
                ("app-l2", "domains.canonical"): {
                    "api": ["api1.l2.example.org", "api2.l2.example.org"],
                    "web": "web.l2.example.org",
                },
                ("app-l2", "domains.aliases"): [],
                ("app-l2", "server.status_codes"): {
                    "api": [301, 403],
                    "default": [200, 204],
                },
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l2"])
        self.assertEqual(out["api1.l2.example.org"], [301, 403])
        self.assertEqual(out["api2.l2.example.org"], [301, 403])
        self.assertEqual(out["web.l2.example.org"], [200, 204])  # default list

    def test_status_codes_strings_and_ints_and_out_of_range_ignored(self):
        apps = {"app-l3": {}}
        self._configure_returns(
            {
                ("app-l3", "domains.canonical"): ["l3.example.org"],
                ("app-l3", "domains.aliases"): [],
                ("app-l3", "server.status_codes"): {"default": ["301", 200, 99, 700]},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l3"])
        self.assertEqual(out["l3.example.org"], [301, 200])

    def test_status_codes_deduplicate_preserve_order(self):
        apps = {"app-l4": {}}
        self._configure_returns(
            {
                ("app-l4", "domains.canonical"): ["l4.example.org"],
                ("app-l4", "domains.aliases"): [],
                ("app-l4", "server.status_codes"): {
                    "default": [301, 302, 301, 302, 200]
                },
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l4"])
        self.assertEqual(out["l4.example.org"], [301, 302, 200])  # dedup but keep order

    def test_key_specific_int_overrides_default_list(self):
        apps = {"app-l5": {}}
        self._configure_returns(
            {
                ("app-l5", "domains.canonical"): {"console": ["c1.l5.example.org"]},
                ("app-l5", "domains.aliases"): [],
                ("app-l5", "server.status_codes"): {
                    "console": 301,
                    "default": [200, 204],
                },
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l5"])
        self.assertEqual(
            out["c1.l5.example.org"], [301]
        )  # per-key int beats default list

    def test_key_specific_list_overrides_default_int(self):
        apps = {"app-l6": {}}
        self._configure_returns(
            {
                ("app-l6", "domains.canonical"): {"api": "api.l6.example.org"},
                ("app-l6", "domains.aliases"): [],
                ("app-l6", "server.status_codes"): {"api": [301, 403], "default": 200},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l6"])
        self.assertEqual(out["api.l6.example.org"], [301, 403])

    def test_invalid_default_list_falls_back_to_default_ok(self):
        apps = {"app-l7": {}}
        self._configure_returns(
            {
                ("app-l7", "domains.canonical"): ["l7.example.org"],
                ("app-l7", "domains.aliases"): [],
                ("app-l7", "server.status_codes"): {
                    "default": ["x", 42.42, {}, 700, 99]
                },
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l7"])
        self.assertEqual(out["l7.example.org"], [200, 302, 301])

    def test_key_with_invalid_list_uses_default_list(self):
        apps = {"app-l8": {}}
        self._configure_returns(
            {
                ("app-l8", "domains.canonical"): {"web": "web.l8.example.org"},
                ("app-l8", "domains.aliases"): [],
                ("app-l8", "server.status_codes"): {
                    "web": ["foo", None],
                    "default": [204, 206],
                },
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l8"])
        self.assertEqual(out["web.l8.example.org"], [204, 206])

    def test_key_and_default_both_invalid_falls_back_to_default_ok(self):
        apps = {"app-l9": {}}
        self._configure_returns(
            {
                ("app-l9", "domains.canonical"): {"api": "api.l9.example.org"},
                ("app-l9", "domains.aliases"): [],
                ("app-l9", "server.status_codes"): {
                    "api": ["bad"],
                    "default": ["also", "bad"],
                },
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l9"])
        self.assertEqual(out["api.l9.example.org"], [200, 302, 301])

    def test_aliases_still_forced_to_301_even_with_default_list(self):
        apps = {"app-l10": {}}
        self._configure_returns(
            {
                ("app-l10", "domains.canonical"): ["l10.example.org"],
                ("app-l10", "domains.aliases"): ["alias.l10.example.org"],
                ("app-l10", "server.status_codes"): {"default": [204, 206]},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l10"])
        self.assertEqual(out["l10.example.org"], [204, 206])
        self.assertEqual(out["alias.l10.example.org"], [301])

    def test_keyed_canonical_with_mixed_scalar_and_list_domains(self):
        apps = {"app-l11": {}}
        self._configure_returns(
            {
                ("app-l11", "domains.canonical"): {
                    "api": "api.l11.example.org",
                    "view": ["v1.l11.example.org", "v2.l11.example.org"],
                },
                ("app-l11", "domains.aliases"): [],
                ("app-l11", "server.status_codes"): {
                    "view": [301, 307],
                    "default": [200, 204],
                },
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-l11"])
        self.assertEqual(out["api.l11.example.org"], [200, 204])
        self.assertEqual(out["v1.l11.example.org"], [301, 307])
        self.assertEqual(out["v2.l11.example.org"], [301, 307])

    def test_expectations_keys_are_sorted_alphabetically(self):
        apps = {"app-sort": {}}
        self._configure_returns(
            {
                ("app-sort", "domains.canonical"): [
                    "b.example.org",
                    "a.example.org",
                    "c.example.org",
                ],
                ("app-sort", "domains.aliases"): ["alias.example.org"],
                ("app-sort", "server.status_codes"): {"default": 200},
            }
        )
        out = self.mod.web_health_expectations(apps, group_names=["app-sort"])

        keys = list(out.keys())
        self.assertEqual(keys, sorted(keys))

    def test_expectations_keys_sorted_with_redirects_and_www(self):
        apps = {}
        out = self.mod.web_health_expectations(
            apps,
            group_names=["dummy-app"],
            www_enabled=True,
            redirect_maps=[
                {"source": "redir-b.example.org"},
                {"source": "redir-a.example.org"},
            ],
        )

        keys = list(out.keys())
        self.assertEqual(keys, sorted(keys))

    ONION = "abc123def456ghij789klmno000pqrstuvwx111yz222abc333def444gh.onion"

    def _app_a(self, canonical=None, status_codes=None, aliases=None, networks=None):
        returns = {
            ("app-a", "domains.canonical"): (
                [f"a.{DOMAIN}"] if canonical is None else canonical
            ),
        }
        if status_codes is not None:
            returns[("app-a", "server.status_codes")] = status_codes
        if aliases is not None:
            returns[("app-a", "domains.aliases")] = aliases
        if networks is not None:
            returns[("app-a", "networks")] = networks
        self._configure_returns(returns)
        return {"app-a": {}}

    def _served(self, apps, served):
        return self.mod.web_health_expectations(
            apps,
            group_names=list(apps),
            primary_domain=DOMAIN,
            node_onion=self.ONION,
            served_domains=served,
        )

    def test_served_tor_only_replaces_clearnet(self):
        out = self._served(self._app_a(), {"app-a": [f"a.{self.ONION}"]})
        self.assertEqual(out, {f"a.{self.ONION}": [200, 302, 301]})

    def test_served_multi_lists_both_networks(self):
        out = self._served(self._app_a(), {"app-a": [f"a.{DOMAIN}", f"a.{self.ONION}"]})
        self.assertEqual(
            out,
            {
                f"a.{DOMAIN}": [200, 302, 301],
                f"a.{self.ONION}": [200, 302, 301],
            },
        )

    def test_served_onion_inherits_clearnet_status_codes(self):
        out = self._served(
            self._app_a(
                canonical={"default": [f"a.{DOMAIN}"]},
                status_codes={"default": [301, 200]},
            ),
            {
                "app-a": {
                    "default": f"a.{DOMAIN}",
                    "default_onion": f"a.{self.ONION}",
                }
            },
        )
        self.assertEqual(
            out, {f"a.{DOMAIN}": [301, 200], f"a.{self.ONION}": [301, 200]}
        )

    def test_aliases_survive_the_served_view(self):
        out = self._served(
            self._app_a(aliases=[f"old.{DOMAIN}"]), {"app-a": [f"a.{self.ONION}"]}
        )
        self.assertEqual(
            out,
            {f"a.{self.ONION}": [200, 302, 301], f"old.{DOMAIN}": [301]},
        )

    def test_handover_siblings_outside_the_canonical_network_expect_302(self):
        apps = self._app_a(
            status_codes={"default": [200, 301]},
            networks={"reachability": {"handover": True}},
        )
        out = self._served(apps, {"app-a": [f"a.{DOMAIN}", f"a.{self.ONION}"]})
        self.assertEqual(out, {f"a.{DOMAIN}": [200, 301], f"a.{self.ONION}": [302]})

    def test_a_redirect_source_expects_301_on_every_network_sibling(self):
        apps = self._app_a(networks={"reachability": {"handover": True}})
        out = self.mod.web_health_expectations(
            apps,
            group_names=["app-a"],
            primary_domain=DOMAIN,
            node_onion=self.ONION,
            served_domains={"app-a": [f"a.{DOMAIN}", f"a.{self.ONION}"]},
            redirect_maps=[{"source": f"a.{DOMAIN}"}],
        )
        self.assertEqual(out, {f"a.{DOMAIN}": [301], f"a.{self.ONION}": [301]})

    def test_app_missing_from_served_keeps_declared_domains(self):
        out = self._served(self._app_a(), {})
        self.assertEqual(out, {f"a.{DOMAIN}": [200, 302, 301]})

    def test_www_is_added_for_clearnet_only(self):
        apps = self._app_a()
        out = self.mod.web_health_expectations(
            apps,
            www_enabled=True,
            group_names=["app-a"],
            primary_domain=DOMAIN,
            node_onion=self.ONION,
            served_domains={"app-a": [f"a.{DOMAIN}", f"a.{self.ONION}"]},
        )
        self.assertIn(f"www.a.{DOMAIN}", out)
        self.assertNotIn(f"www.a.{self.ONION}", out)

    COMPOSITIONS = "/opt/compose/"
    STATE_FILE = ".app-control-state"

    def _targets(self, expectations, applications, served):
        return self.mod.web_health_targets(
            expectations,
            applications,
            served,
            True,
            self.COMPOSITIONS,
            self.STATE_FILE,
        )

    def test_targets_use_the_per_domain_scheme_and_network_timeout(self):
        served = {"app-a": [f"a.{DOMAIN}", f"a.{self.ONION}"]}
        targets = self._targets(
            {f"a.{DOMAIN}": [200], f"a.{self.ONION}": [200]},
            {"app-a": {}},
            served,
        )
        self.assertEqual(
            targets[f"a.{DOMAIN}"],
            {
                "codes": [200],
                "scheme": "https",
                "timeout": 10,
                "paused_marker": "",
                "application_id": "app-a",
            },
        )
        self.assertEqual(
            targets[f"a.{self.ONION}"],
            {
                "codes": [200],
                "scheme": "http",
                "timeout": 30,
                "paused_marker": "",
                "application_id": "app-a",
            },
        )

    def test_targets_follow_an_app_tls_override(self):
        targets = self._targets(
            {f"a.{DOMAIN}": [200]},
            {
                "app-a": {
                    "server": {"tls": {"enabled": False}},
                    "services": {"semaphore": {"control": False}},
                }
            },
            {"app-a": [f"a.{DOMAIN}"]},
        )
        self.assertEqual(targets[f"a.{DOMAIN}"]["scheme"], "http")

    def test_targets_of_an_unknown_domain_use_the_global_default(self):
        targets = self._targets({"elsewhere.example": [301]}, {}, {})
        self.assertEqual(targets["elsewhere.example"]["scheme"], "https")
        self.assertEqual(targets["elsewhere.example"]["paused_marker"], "")
        self.assertEqual(targets["elsewhere.example"]["application_id"], "")

    def test_a_controlled_app_points_its_targets_at_its_state_marker(self):
        targets = self._targets(
            {f"a.{DOMAIN}": [200]},
            {"web-app-wiki": {"services": {"semaphore": {"control": True}}}},
            {"web-app-wiki": [f"a.{DOMAIN}"]},
        )
        self.assertEqual(
            targets[f"a.{DOMAIN}"]["paused_marker"],
            "/opt/compose/wiki/.app-control-state",
        )

    def test_an_app_outside_app_control_has_no_state_marker(self):
        targets = self._targets(
            {f"a.{DOMAIN}": [200]},
            {"web-app-wiki": {"services": {"semaphore": {"control": False}}}},
            {"web-app-wiki": [f"a.{DOMAIN}"]},
        )
        self.assertEqual(targets[f"a.{DOMAIN}"]["paused_marker"], "")

    # --------- Reverse-proxy bare apex gating ---------

    def _proxy_apex_app(self):
        self._configure_returns({("svc-prx-openresty", "domains.canonical"): [DOMAIN]})
        return {"svc-prx-openresty": {}}

    def test_apex_dropped_when_rdr_domains_not_deployed(self):
        out = self.mod.web_health_expectations(
            self._proxy_apex_app(),
            group_names=["svc-prx-openresty"],
            primary_domain=DOMAIN,
        )
        self.assertEqual(out, {})

    def test_apex_kept_when_rdr_domains_deployed(self):
        out = self.mod.web_health_expectations(
            self._proxy_apex_app(),
            group_names=["svc-prx-openresty", "web-opt-rdr-domains"],
            primary_domain=DOMAIN,
        )
        self.assertEqual(out, {DOMAIN: [200, 302, 301]})

    def test_onion_apex_dropped_when_rdr_domains_not_deployed(self):
        out = self.mod.web_health_expectations(
            self._proxy_apex_app(),
            group_names=["svc-prx-openresty"],
            primary_domain=DOMAIN,
            node_onion=self.ONION,
            served_domains={"svc-prx-openresty": [DOMAIN, self.ONION]},
        )
        self.assertEqual(out, {})

    def _routed_app(self, routes):
        self._configure_returns(
            {
                ("app-a", "domains.canonical"): ["a.example.org"],
                ("app-a", "domains.aliases"): ["alias.example.org"],
                ("app-a", "server.status_codes"): {"default": 200},
                ("app-a", "routes"): routes,
            }
        )
        return {"app-a": {}}

    @staticmethod
    def _expects_refusal(out) -> bool:
        return 403 in out["a.example.org"]

    def test_a_narrowed_route_keeps_the_expectation(self):
        apps = self._routed_app({})
        plain = self.mod.web_health_expectations(apps, group_names=["app-a"])
        apps = self._routed_app(
            {"paths": {"api": {"location": "^~ /api/", "class": "internal"}}}
        )
        routed = self.mod.web_health_expectations(apps, group_names=["app-a"])
        self.assertEqual(routed, plain)
        self.assertFalse(self._expects_refusal(routed))

    def test_a_narrowed_public_expects_403(self):
        apps = self._routed_app({})
        out = self.mod.web_health_expectations(
            apps, group_names=["app-a"], public_narrowed=True
        )
        self.assertTrue(self._expects_refusal(out))
        self.assertIn(200, out["a.example.org"])
        self.assertEqual(out["alias.example.org"], [301])

    def test_the_health_check_catches_a_narrowed_public_without_403(self):
        apps = self._routed_app({})
        without_rule = self.mod.web_health_expectations(apps, group_names=["app-a"])
        self.assertFalse(self._expects_refusal(without_rule))


if __name__ == "__main__":
    unittest.main()
