from __future__ import annotations

import json
import unittest
from ipaddress import IPv4Address, IPv6Address

from ansible.module_utils.parsing.convert_bool import boolean as ansible_boolean
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

TEMPLATE = (
    PROJECT_ROOT
    / "roles"
    / "web-app-bigbluebutton"
    / "templates"
    / "compose.override.yml.j2"
)

LEGACY_LISTEN_IPS = '[{"ip":"0.0.0.0","announcedIp":"${EXTERNAL_IPv4}"}]'


def _lookup(name, *_terms, **_kwargs):
    if name in ("config", "tls"):
        return False
    return ""


def _sfu_environment(ip6_enabled: bool) -> dict:
    env = Environment(
        undefined=StrictUndefined,
        trim_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = ansible_boolean
    env.globals["lookup"] = _lookup
    rendered = env.from_string(read_text(str(TEMPLATE))).render(
        application_id="web-app-bigbluebutton",
        domain="bbb.example",
        BBB_COLLABORA_ENABLED=False,
        BBB_GREENLIGHT_ENABLED=False,
        BBB_RECORDING_ENABLED=False,
        BBB_COTURN_LOCAL_ENABLED=False,
        BBB_IP6_ENABLED=ip6_enabled,
        BBB_WORKERS_WEBRTC_SFU=1,
    )
    return load_yaml_str(rendered)["services"]["webrtc-sfu"]["environment"]


class TestMediaListenIps(unittest.TestCase):
    def test_legacy_renders_the_listener_of_main(self):
        self.assertEqual(
            _sfu_environment(False)["MS_WEBRTC_LISTEN_IPS"], LEGACY_LISTEN_IPS
        )

    def test_standard_adds_an_ipv6_listener_announcing_the_ipv6_address(self):
        listen_ips = json.loads(_sfu_environment(True)["MS_WEBRTC_LISTEN_IPS"])
        self.assertEqual(
            listen_ips,
            [
                {"ip": str(IPv4Address(0)), "announcedIp": "${EXTERNAL_IPv4}"},
                {"ip": str(IPv6Address(0)), "announcedIp": "${EXTERNAL_IPv6}"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
