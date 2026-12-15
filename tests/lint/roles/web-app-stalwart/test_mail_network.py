from __future__ import annotations

import importlib
import unittest

from utils.networks.render import (
    compute_external_network_roles,
    render_compose_networks,
    render_container_networks,
)
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-stalwart.test_mail_network"
)
MODES = _unit.MODES
NETWORK = _unit.NETWORK
PROVIDER = _unit.PROVIDER
ROLES = _unit.ROLES
_kwargs = _unit._kwargs
_meta = _unit._meta
_rendered = _unit._rendered


def _consumers() -> list[str]:
    roles = []
    for path in sorted(ROLES.glob(f"*/{ROLE_FILE_META_SERVICES}")):
        role = path.relative_to(ROLES).parts[0]
        email = _meta(role, ROLE_FILE_META_SERVICES).get("email")
        if role == PROVIDER or not isinstance(email, dict):
            continue
        if all(
            str(_rendered(email.get(flag), role)).lower() == "true"
            for flag in ("enabled", "shared")
        ):
            roles.append(role)
    return roles


class TestMailNetworkTopology(unittest.TestCase):
    def test_every_mail_consumer_joins_the_mail_network(self):
        consumers = _consumers()
        self.assertIn("web-app-gitea", consumers)
        self.assertIn("web-app-nextcloud", consumers)
        for mode in MODES:
            for consumer in consumers:
                with self.subTest(mode=mode, consumer=consumer):
                    attachment = render_container_networks(
                        entity_name=entity_name, **_kwargs(consumer, mode)
                    )
                    definition = render_compose_networks(
                        entity_name=entity_name, **_kwargs(consumer, mode)
                    )
                    self.assertIn(f"  {NETWORK}:\n    {{}}", attachment)
                    self.assertIn(f"  {NETWORK}:\n    external: true", definition)
                    external = compute_external_network_roles(**_kwargs(consumer, mode))
                    self.assertIn(PROVIDER, external)


if __name__ == "__main__":
    unittest.main()
