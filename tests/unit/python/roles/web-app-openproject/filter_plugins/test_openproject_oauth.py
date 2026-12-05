import importlib.util
import unittest

from ansible.errors import AnsibleFilterError

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-openproject"
PLUGIN = ROLE / "filter_plugins" / "openproject_oauth.py"

_spec = importlib.util.spec_from_file_location("openproject_oauth", PLUGIN)
_mod = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_mod)

openproject_loopback_clients = _mod.openproject_loopback_clients
openproject_loopback_redirect_refusal = _mod.openproject_loopback_redirect_refusal
FilterModule = _mod.FilterModule

CALLBACK = "http://localhost:8737/api/connect/openproject/callback"


def _client(**changes):
    return {"name": "Hub", "scopes": "api_v3", "redirect_uris": [CALLBACK], **changes}


class TestLoopbackRedirect(unittest.TestCase):
    def test_localhost_with_an_explicit_port_is_accepted(self):
        for uri in (CALLBACK, "https://localhost:443/cb", "http://LOCALHOST:1/"):
            with self.subTest(uri=uri):
                self.assertEqual(openproject_loopback_redirect_refusal(uri), "")

    def test_negative_control_everything_else_is_refused(self):
        refused = {
            "portless": "http://localhost/api/connect/openproject/callback",
            "empty port": "http://localhost:/cb",
            "port zero": "http://localhost:0/cb",
            "port out of range": "http://localhost:65536/cb",
            "wildcard host": "http://*.localhost:8737/cb",
            "subdomain of localhost": "http://hub.localhost:8737/cb",
            "trailing dot": "http://localhost.:8737/cb",
            "ipv4 loopback": "http://127.0.0.1:8737/cb",
            "ipv6 loopback": "http://[::1]:8737/cb",
            "public host": "http://example.org:8737/cb",
            "public host over https": "https://example.org:443/cb",
            "host behind credentials": "http://localhost:8737@example.org/cb",
            "credentials": "http://user:pw@localhost:8737/cb",
            "fragment": f"{CALLBACK}#frag",
            "native scheme": "com.example.app://localhost:8737/cb",
            "whitespace": f"{CALLBACK} http://example.org:1/",
            "padding": f" {CALLBACK}",
            "not a string": 8737,
        }
        for case, uri in refused.items():
            with self.subTest(case=case):
                self.assertNotEqual(openproject_loopback_redirect_refusal(uri), "")


class TestLoopbackClients(unittest.TestCase):
    def test_clients_become_public_doorkeeper_records(self):
        records = openproject_loopback_clients(
            {
                "zeta": _client(redirect_uris=[CALLBACK, "http://localhost:9/cb"]),
                "alpha": _client(),
            }
        )
        self.assertEqual([record["uid"] for record in records], ["alpha", "zeta"])
        self.assertEqual(
            records[1]["redirect_uri"].split("\n"), [CALLBACK, "http://localhost:9/cb"]
        )
        self.assertNotIn("secret", records[0])

    def test_no_clients_register_nothing(self):
        self.assertEqual(openproject_loopback_clients({}), [])

    def test_negative_control_a_bad_client_aborts_the_run(self):
        refused = {
            "portless redirect": _client(redirect_uris=["http://localhost/cb"]),
            "wildcard redirect": _client(redirect_uris=["http://x.localhost:1/cb"]),
            "one bad among good": _client(
                redirect_uris=[CALLBACK, "http://example.org:1/cb"]
            ),
            "no redirect": _client(redirect_uris=[]),
            "redirect not a list": _client(redirect_uris=CALLBACK),
            "extra scope": _client(scopes="api_v3 scim_v2"),
            "no scope": _client(scopes=""),
            "no name": _client(name=" "),
        }
        for case, client in refused.items():
            with self.subTest(case=case), self.assertRaises(AnsibleFilterError):
                openproject_loopback_clients({"hub": client})

    def test_a_non_mapping_is_refused(self):
        for value in (None, [], "hub"):
            with self.subTest(value=value), self.assertRaises(AnsibleFilterError):
                openproject_loopback_clients(value)

    def test_the_shipped_clients_pass_the_gate(self):
        openproject = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["openproject"]
        clients = openproject["oauth"]["loopback_clients"]
        records = openproject_loopback_clients(clients)
        self.assertEqual(len(records), len(clients))


class TestFilterModule(unittest.TestCase):
    def test_registers_the_clients_filter(self):
        self.assertIs(
            FilterModule().filters()["openproject_loopback_clients"],
            openproject_loopback_clients,
        )


if __name__ == "__main__":
    unittest.main()
