"""Unit tests for ``plugins/lookup/roles_with_service.py``.

The lookup enumerates consumer roles for a given service by walking the
merged applications mapping. The applications loader is mocked so the
tests stay hermetic — no filesystem access into ``roles/``.
"""

import importlib.util
import unittest.mock as mock
from urllib.parse import urlsplit

from tests.unit.python.plugins.lookup import PROJECT_ROOT
from utils.cache.applications import applications_at
from utils.networks.reachability import network_of

ONION = "abcdefghijklmnopqrstuvwxyz234567abcdefghijklmnopqrstuvw.onion"
NETWORK_APPLICATIONS = {
    role: {
        "services": {"design": {"enabled": True, "shared": True}},
        "domains": {"canonical": [f"{name}.example.com"]},
    }
    for role, name in (
        ("web-app-keycloak", "auth"),
        ("web-app-moodle", "academy"),
        ("web-app-nextcloud", "cloud"),
    )
}
ONION_URL_HOSTS = {
    "web-app-moodle": f"academy.{ONION}",
    "web-app-nextcloud": f"cloud.{ONION}",
}


def _load_module(rel_path: str, name: str):
    path = PROJECT_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class _DummyTemplar:
    def __init__(self, available_variables):
        self.available_variables = available_variables

    def template(self, value):
        return value


class RolesWithServiceHarness:
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "plugins/lookup/roles_with_service.py",
            "lookup_roles_with_service",
        )

    def _make_lookup(self, available_vars: dict | None = None):
        lm = self.mod.LookupModule()
        lm._templar = _DummyTemplar(available_vars or {})
        lm._loader = mock.MagicMock()
        return lm

    def _run(
        self,
        terms,
        applications: dict,
        vars_: dict | None = None,
        url_host: str | None = None,
        url_hosts: dict | None = None,
        handover: frozenset = frozenset(),
        **kwargs,
    ):
        """Run the lookup with the ``applications``, ``tls``,
        ``canonical_url``, ``network_url`` and ``network_handover`` sub-lookups patched to stay
        hermetic; any other sub-lookup raises ``KeyError``. The stubbed tls
        answers ``[role_id, "url.base"]`` and the stubbed canonical_url
        ``[role_id, key]`` with the role's own configured domain, which is what
        a clearnet deployment resolves; pass ``url_host`` (every role) or
        ``url_hosts`` (per role) to model a deployment whose URL host differs,
        such as an onion one. A role in ``handover`` hands every sibling outside
        its canonical network over."""
        lookup = self._make_lookup(vars_ or {})
        resolve = self.mod._resolve_canonical_domain

        class _StubTls:
            def run(self, terms_, variables=None, **kwargs):
                role = str(terms_[0])
                host = (
                    (url_hosts or {}).get(role)
                    or url_host
                    or resolve(role, applications.get(role, {}))
                )
                return [f"https://{host or role + '.example.com'}"]

        class _StubHandover:
            def run(self, terms_, variables=None, **kwargs):
                role, domain = str(terms_[0]), str(terms_[1])
                canonical = resolve(role, applications.get(role, {}))
                return [
                    role in handover and network_of(domain) != network_of(canonical)
                ]

        named = self.mod._resolve_named_canonical_domain

        class _StubCanonicalUrl:
            def run(self, terms_, variables=None, **kwargs):
                role, key = str(terms_[0]), str(terms_[1])
                host = (
                    (url_hosts or {}).get(role)
                    or url_host
                    or named(role, applications.get(role, {}), key)
                )
                return [f"https://{host}"]

        class _StubNetworkUrl:
            def run(self, terms_, variables=None, **kwargs):
                if network_of(variables["domain"]) != "tor":
                    return list(terms_)
                return [f"http://{urlsplit(terms_[0]).hostname.split('.')[0]}.{ONION}"]

        class _StubApplications:
            def run(self, terms_, variables=None, paths=None, **kwargs):
                if paths is None:
                    return [applications]
                return [applications_at(applications, paths)]

        stubs = {
            "applications": _StubApplications(),
            "tls": _StubTls(),
            "canonical_url": _StubCanonicalUrl(),
            "network_url": _StubNetworkUrl(),
            "network_handover": _StubHandover(),
        }

        def _dispatch(name, **_kwargs):
            return stubs[name]

        with mock.patch.object(self.mod.lookup_loader, "get", side_effect=_dispatch):
            return lookup.run(terms, variables=vars_ or {}, **kwargs)
