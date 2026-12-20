from __future__ import annotations

import importlib.util
import sys
import unittest
import unittest.mock as mock

from . import PROJECT_ROOT


def _load_module(rel_path: str, name: str):
    path = PROJECT_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class _DummyTemplar:
    def __init__(self, available_variables: dict | None = None):
        self.available_variables = available_variables or {}


def _app(service_enabled, domain="filer.example.com"):
    return {
        "domains": {"canonical": {"filer": domain}},
        "services": {"filer": {"enabled": service_enabled, "domains": ["filer"]}},
    }


class CspSkipDomainsLookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = _load_module(
            "roles/svc-ctl-hlth-csp/lookup_plugins/csp_skip_domains.py",
            "csp_skip_domains_lookup",
        )

    def _run(self, applications, domains=None, **kwargs):
        lm = self.module.LookupModule()
        lm._templar = _DummyTemplar()
        lm._loader = mock.MagicMock()
        results = {"applications": applications, "domains": domains or {}}
        with mock.patch.object(self.module, "lookup_loader") as loader_mock:
            loader_mock.get.side_effect = lambda name, **_k: mock.MagicMock(
                run=lambda *_a, **_kw: [results[name]]
            )
            return lm.run(terms=[], variables={}, **kwargs)[0]

    def test_a_handover_role_skips_its_siblings_outside_the_canonical_network(self):
        apps = {
            "web-app-chat": {"networks": {"reachability": {"handover": True}}},
            "web-app-wiki": {},
        }
        domains = {
            "web-app-chat": ["chat.example.com", "chat.node.onion"],
            "web-app-wiki": ["wiki.example.com", "wiki.node.onion"],
        }
        self.assertEqual(self._run(apps, domains), ["chat.node.onion"])

    def test_empty_applications_returns_empty_list(self):
        self.assertEqual(self._run({}), [])

    def test_non_mapping_applications_returns_empty(self):
        self.assertEqual(self._run([]), [])

    def test_a_disabled_service_hides_its_canonical_domain(self):
        self.assertEqual(
            self._run({"web-svc-seaweedfs": _app(False)}),
            ["filer.example.com"],
        )

    def test_an_enabled_service_keeps_its_domain_under_probe(self):
        self.assertEqual(self._run({"web-svc-seaweedfs": _app(True)}), [])

    def test_a_service_without_domains_is_ignored(self):
        apps = {
            "web-app-foo": {
                "domains": {"canonical": {"web": "foo.example.com"}},
                "services": {"worker": {"enabled": False}},
            }
        }
        self.assertEqual(self._run(apps), [])

    def test_the_selection_filters_which_apps_are_inspected(self):
        apps = {
            "web-app-a": _app(False, "a.example.com"),
            "web-app-b": _app(False, "b.example.com"),
        }
        self.assertEqual(
            self._run(apps, group_names=["web-app-a"]),
            ["a.example.com"],
        )

    def test_an_app_switching_hlth_csp_off_skips_exactly_its_domains(self):
        apps = {
            "web-app-chat": {"services": {"hlth_csp": {"enabled": False}}},
            "web-app-wiki": {},
            "web-app-blog": {
                "services": {"hlth_csp": {"enabled": True, "shared": True}}
            },
        }
        domains = {
            "web-app-chat": ["chat.example.com", "talk.example.com"],
            "web-app-wiki": ["wiki.example.com"],
            "web-app-blog": ["blog.example.com"],
        }
        self.assertEqual(
            self._run(apps, domains),
            ["chat.example.com", "talk.example.com"],
        )

    def test_an_opt_out_outside_the_selection_skips_nothing(self):
        apps = {
            "web-app-chat": {"services": {"hlth_csp": {"enabled": False}}},
            "web-app-wiki": {},
        }
        domains = {
            "web-app-chat": ["chat.example.com"],
            "web-app-wiki": ["wiki.example.com"],
        }
        self.assertEqual(self._run(apps, domains, group_names=["web-app-wiki"]), [])

    def test_group_names_csv_string_is_accepted(self):
        apps = {
            "web-app-a": _app(False, "a.example.com"),
            "web-app-b": _app(False, "b.example.com"),
        }
        self.assertEqual(
            self._run(apps, group_names="web-app-a,web-app-b"),
            ["a.example.com", "b.example.com"],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
