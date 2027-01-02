# covers: plugins/lookup/turn_peers.py utils/__init__.py utils/networks/__init__.py utils/networks/address.py
import importlib.util
import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from . import PROJECT_ROOT


def _load_module():
    path = PROJECT_ROOT / "plugins/lookup/turn_peers.py"
    spec = importlib.util.spec_from_file_location("lookup_turn_peers", str(path))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _peer(host, subnet="192.168.41.0/24"):
    return {"networks": {"local": {"subnet": subnet, "turn_peer_host": host}}}


class TurnPeersLookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module()

    def setUp(self):
        self._original_loader = self.mod.lookup_loader
        self.applications: dict = {}
        loader_mock = mock.MagicMock()
        loader_mock.get.return_value = mock.MagicMock(
            run=lambda *_a, **_k: [self.applications]
        )
        self.mod.lookup_loader = loader_mock

    def tearDown(self):
        self.mod.lookup_loader = self._original_loader

    def _run(self, group_names, terms=()):
        lookup = self.mod.LookupModule()
        lookup._loader = mock.MagicMock()
        lookup._templar = mock.MagicMock()
        return lookup.run(list(terms), variables={"group_names": list(group_names)})

    def test_a_term_returns_that_role_s_peer(self):
        self.applications = {
            "web-app-nextcloud": _peer(250),
            "web-app-other": _peer(7, "192.168.42.0/24"),
        }
        self.assertEqual(
            self._run([], terms=("web-app-nextcloud", "web-app-other")),
            ["192.168.41.250", "192.168.42.7"],
        )

    def test_a_term_without_a_peer_fails_loudly(self):
        self.applications = {"web-app-plain": {"services": {}}}
        with self.assertRaises(AnsibleError):
            self._run([], terms=("web-app-plain",))

    def test_the_peer_follows_an_overridden_subnet(self):
        self.applications = {"web-app-nextcloud": _peer(250, "192.168.141.0/24")}
        self.assertEqual(self._run(["web-app-nextcloud"]), [["192.168.141.250"]])

    def test_only_deployed_roles_contribute(self):
        self.applications = {
            "web-app-nextcloud": _peer(250),
            "web-app-other": _peer(250, "192.168.42.0/24"),
        }
        self.assertEqual(
            self._run(["web-app-nextcloud", "web-svc-coturn"]), [["192.168.41.250"]]
        )

    def test_roles_without_a_peer_contribute_nothing(self):
        self.applications = {
            "web-svc-coturn": {"networks": {"local": {"subnet": "192.168.68.0/24"}}},
            "web-app-plain": {"services": {}},
            "web-app-odd": {"networks": "none"},
        }
        self.assertEqual(
            self._run(["web-svc-coturn", "web-app-plain", "web-app-odd", "all"]), [[]]
        )

    def test_peers_are_sorted_and_deduplicated(self):
        self.applications = {
            "web-app-b": _peer(250, "192.168.42.0/24"),
            "web-app-a": _peer(250),
        }
        self.assertEqual(
            self._run(["web-app-b", "web-app-a", "web-app-b"]),
            [["192.168.41.250", "192.168.42.250"]],
        )

    def test_a_peer_outside_an_ipv4_subnet_fails_loudly(self):
        for host, subnet in (
            (1, "192.168.41.0/24"),
            (255, "192.168.41.0/24"),
            ("250", "192.168.41.0/24"),
            (5, "fd3c:9a51:7e02::/64"),
            (250, ""),
        ):
            with self.subTest(host=host, subnet=subnet):
                self.applications = {"web-app-nextcloud": _peer(host, subnet)}
                with self.assertRaises(AnsibleError):
                    self._run(["web-app-nextcloud"])


if __name__ == "__main__":
    unittest.main()
