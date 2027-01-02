"""Integration test: Janus of Nextcloud Talk and coturn share one network in swarm.

Against the real role tree. coturn relays media to its peer over a bridge both
join, so the two stacks have to name, create and join the same network, and no
other service may be on it.
"""

from __future__ import annotations

import contextlib
import copy
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.template import Templar

from plugins.lookup.applications import LookupModule as ApplicationsLookup
from utils.cache.base import _fingerprint_scope
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.networks import MEDIA_NET
from utils.roles.mapping import ROLE_FILE_META_NETWORKS
from utils.tests.caches import reset_caches

from . import PROJECT_ROOT

ROLES_DIR = PROJECT_ROOT / "roles"
PROVIDER = "web-svc-coturn"
TALK = "web-app-nextcloud"
MEDIA_SERVICES = {PROVIDER: "coturn", TALK: "talk"}
OTHER_CONSUMERS = (
    "web-app-bigbluebutton",
    "web-app-matrix",
    "web-app-opentalk",
    "web-app-socialhome",
)
NETWORK = "coturn-media"


class TestJanusAndCoturnShareTheMediaNetwork(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        scope = contextlib.ExitStack()
        cls.addClassCleanup(scope.close)
        scope.enter_context(_fingerprint_scope())
        cls.addClassCleanup(reset_caches, files_changed=False)
        reset_caches(files_changed=False)
        applications = ApplicationsLookup()
        applications._templar = Templar(loader=DataLoader())
        cls.applications = applications.run(
            [], variables=cls._variables({}, PROVIDER), roles_dir=str(ROLES_DIR)
        )[0]

    @staticmethod
    def _variables(applications: dict, application_id: str) -> dict:
        return {
            "applications": copy.deepcopy(applications),
            "users": {},
            "DOMAIN_PRIMARY": "infinito.test",
            "SYSTEM_EMAIL_DOMAIN": "infinito.test",
            "DIR_COMPOSITIONS": "/opt/compose/",
            "group_names": [
                "svc-prx-openresty",
                "svc-db-mariadb",
                PROVIDER,
                TALK,
                *OTHER_CONSUMERS,
            ],
            "DEPLOYMENT_MODE": "swarm",
            "application_id": application_id,
            "networks": {"internet": {"ip4": "198.51.100.7", "ip6": "", "dns": ""}},
        }

    def _run(self, name: str, application_id: str, **kwargs):
        loader = DataLoader()
        plugin = lookup_loader.get(name, loader=loader, templar=Templar(loader=loader))
        variables = self._variables(self.applications, application_id)
        return plugin.run([], variables=variables, **kwargs)[0]

    def test_both_stacks_create_and_reference_the_same_network(self) -> None:
        subnet = load_yaml(str(ROLES_DIR / PROVIDER / ROLE_FILE_META_NETWORKS))[
            "overlay"
        ][MEDIA_NET]["subnet"]
        for application_id in MEDIA_SERVICES:
            with self.subTest(application=application_id):
                self.assertEqual(
                    self._run("media_networks", application_id),
                    [{"name": NETWORK, "subnet": subnet}],
                )
                defined = load_yaml_str(self._run("compose_networks", application_id))
                self.assertEqual(defined["networks"][NETWORK], {"external": True})

    def test_only_a_service_that_exchanges_media_joins_it(self) -> None:
        for application_id in MEDIA_SERVICES:
            with self.subTest(application=application_id):
                asking = load_yaml_str(
                    self._run(
                        "container_networks",
                        application_id,
                        own_network_only=True,
                        media=True,
                    )
                )["networks"]
                self.assertIn(NETWORK, asking)
                self.assertNotIn(
                    NETWORK, self._run("container_networks", application_id)
                )

    def test_a_consumer_without_a_media_service_never_sees_it(self) -> None:
        for application_id in OTHER_CONSUMERS:
            with self.subTest(application=application_id):
                self.assertEqual(self._run("media_networks", application_id), [])
                self.assertNotIn(NETWORK, self._run("compose_networks", application_id))


if __name__ == "__main__":
    unittest.main()
