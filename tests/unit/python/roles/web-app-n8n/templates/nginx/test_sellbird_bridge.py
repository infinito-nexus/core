from __future__ import annotations

import re
import unittest

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

LOCATION_TEMPLATE = "roles/sys-svc-proxy/templates/location/html.conf.j2"
LOCATION_STUB = "location {{ location }} {\n{{ webserver_location_extra_configuration }}\nsso={{ sso_proxy_enabled }}\n}\n"
SUBNET = "10.13.0.0/16"
LOCATIONS = load_yaml_any(
    str(PROJECT_ROOT / "roles/web-app-n8n" / ROLE_FILE_VARS_MAIN)
)["N8N_SELLBIRD_LOCATIONS"]


def render(wireguard_only: bool) -> str:
    """
    Args:
        wireguard_only: value of services.sellbird_bridge.wireguard_only.

    Returns:
        The bridge locations with the shared location body replaced by a stub that echoes its inputs.
    """
    environment = Environment(
        loader=ChoiceLoader(
            [
                DictLoader({LOCATION_TEMPLATE: LOCATION_STUB}),
                FileSystemLoader(str(PROJECT_ROOT)),
            ]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["bool"] = bool
    return environment.get_template(
        "roles/web-app-n8n/templates/nginx/sellbird_bridge.conf.j2"
    ).render(
        N8N_SELLBIRD_LOCATIONS=LOCATIONS,
        N8N_SELLBIRD_WIREGUARD_ONLY=wireguard_only,
        N8N_SELLBIRD_ALLOWED_SUBNET=SUBNET,
    )


def blocks(text: str) -> dict[str, str]:
    return dict(re.findall(r"location \^~ (\S+) \{(.*?)\n\}", text, re.DOTALL))


class TestSellbirdBridgeLocations(unittest.TestCase):
    def test_both_bridge_paths_get_a_location_without_sso(self) -> None:
        rendered = blocks(render(False))
        self.assertEqual(sorted(rendered), sorted(LOCATIONS))
        for body in rendered.values():
            self.assertIn("sso=False", body)

    def test_wireguard_only_narrows_both_paths_to_the_subnet(self) -> None:
        for location, body in blocks(render(True)).items():
            with self.subTest(location=location):
                self.assertRegex(body, rf"allow {re.escape(SUBNET)};\s*deny all;")

    def test_without_wireguard_only_no_path_is_narrowed(self) -> None:
        for location, body in blocks(render(False)).items():
            with self.subTest(location=location):
                self.assertNotIn("allow", body)
                self.assertNotIn("deny", body)


if __name__ == "__main__":
    unittest.main()
