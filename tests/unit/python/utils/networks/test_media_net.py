# covers: ansible.cfg
from __future__ import annotations

import copy
import unittest

from utils.cache.yaml import load_yaml_str
from utils.networks.media_net import media_networks
from utils.networks.render import (
    compute_external_network_roles,
    render_compose_networks,
    render_container_networks,
)

from ._render_helpers import _const_lookup_database, _entity_name, _role_lookup_config

PROVIDER = "web-svc-coturn"
CONSUMER = "web-app-nextcloud"
PLAIN_CONSUMER = "web-app-matrix"
STRANGER = "web-app-gitea"
SUBNET = "192.168.105.240/28"
MEDIA_NETWORK = {"name": "coturn-media", "subnet": SUBNET}
USES = {"services.coturn.enabled": True, "services.coturn.shared": True}

REGISTRY: dict = {
    "coturn": {
        "role": PROVIDER,
        "entity_name": "coturn",
        "overlay": {
            "modes": ["swarm"],
            "consumer": {
                "kind": "services_flags",
                "flags": ["enabled", "shared", "media"],
            },
            "media_net": {"subnet": SUBNET},
        },
    },
}


def _inputs(application_id, mode="swarm", registry=None):
    return {
        "application_id": application_id,
        "deployment_mode": mode,
        "registry": registry or REGISTRY,
        "lookup_config": _role_lookup_config(
            {CONSUMER: {**USES, "services.coturn.media": True}, PLAIN_CONSUMER: USES}
        ),
        "lookup_database": _const_lookup_database(),
    }


def _attached(application_id, mode="swarm", **kwargs):
    """Returns:
    The networks one service of ``application_id`` joins, by name.
    """
    rendered = render_container_networks(
        entity_name=_entity_name, **_inputs(application_id, mode), **kwargs
    )
    return (load_yaml_str(rendered) or {}).get("networks") or {}


class TestOnlyAskingServicesJoinTheMediaNetwork(unittest.TestCase):
    def test_provider_and_consumer_meet_on_it_next_to_their_own_network(self):
        for application_id in (PROVIDER, CONSUMER):
            with self.subTest(application=application_id):
                joined = _attached(application_id, own_network_only=True, media=True)
                self.assertIn("coturn-media", joined)

    def test_the_provider_answers_under_its_entity_name(self):
        self.assertEqual(
            _attached(PROVIDER, media=True)["coturn-media"], {"aliases": ["coturn"]}
        )
        self.assertFalse(_attached(CONSUMER, media=True)["coturn-media"])

    def test_a_service_that_does_not_ask_stays_off_it(self):
        for application_id in (PROVIDER, CONSUMER):
            with self.subTest(application=application_id):
                self.assertNotIn("coturn-media", _attached(application_id))

    def test_a_role_without_media_cannot_join_it(self):
        for application_id in (PLAIN_CONSUMER, STRANGER):
            with self.subTest(application=application_id):
                self.assertNotIn("coturn-media", _attached(application_id, media=True))

    def test_compose_has_no_media_network(self):
        for application_id in (PROVIDER, CONSUMER):
            with self.subTest(application=application_id):
                self.assertNotIn(
                    "coturn-media", _attached(application_id, "compose", media=True)
                )
                self.assertEqual(
                    media_networks(**_inputs(application_id, "compose")), []
                )


class TestTheStacksShareOneExternalNetwork(unittest.TestCase):
    def test_provider_and_consumer_reference_it_as_external(self):
        for application_id in (PROVIDER, CONSUMER):
            with self.subTest(application=application_id):
                networks = load_yaml_str(
                    render_compose_networks(
                        entity_name=_entity_name, **_inputs(application_id)
                    )
                )["networks"]
                self.assertEqual(networks["coturn-media"], {"external": True})

    def test_both_pre_create_the_same_network(self):
        for application_id in (PROVIDER, CONSUMER):
            with self.subTest(application=application_id):
                self.assertEqual(
                    media_networks(**_inputs(application_id)), [MEDIA_NETWORK]
                )

    def test_a_role_without_media_pre_creates_none(self):
        for application_id in (PLAIN_CONSUMER, STRANGER):
            with self.subTest(application=application_id):
                self.assertEqual(media_networks(**_inputs(application_id)), [])

    def test_it_is_no_role_network(self):
        self.assertNotIn(PROVIDER, compute_external_network_roles(**_inputs(CONSUMER)))

    def test_a_provider_without_a_subnet_fails_loudly(self):
        registry = copy.deepcopy(REGISTRY)
        registry["coturn"]["overlay"]["media_net"] = {"subnet": ""}
        with self.assertRaisesRegex(ValueError, "overlay.media_net needs a subnet"):
            media_networks(**_inputs(CONSUMER, registry=registry))


if __name__ == "__main__":
    unittest.main()
