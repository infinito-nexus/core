from __future__ import annotations

import re
import unittest

import requests

from utils.annotations.message import warning
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

_SERVICES = PROJECT_ROOT / "roles/web-app-bigbluebutton" / ROLE_FILE_META_SERVICES
_TEMPLATE = "docker-compose.tmpl.yml"
_GITHUB = "https://github.com/"
_ENABLE_IPV6 = re.compile(r"^\s*enable_ipv6\s*:.*$", re.MULTILINE)
_TIMEOUT_SECONDS = 30
_TRACKING_ISSUE = "https://github.com/infinito-nexus/core/issues/3943"


def ipv6_network_switches(source: str) -> list[str]:
    """
    Args:
        source: bbb-docker's ``docker-compose.tmpl.yml``.

    Returns:
        The stripped ``enable_ipv6`` lines it holds, in file order.
    """
    return [line.strip() for line in _ENABLE_IPV6.findall(source)]


def _pinned_template_url() -> str:
    bigbluebutton = load_yaml_any(str(_SERVICES))["bigbluebutton"]
    repository = bigbluebutton["repository"].removeprefix(_GITHUB).removesuffix(".git")
    return f"https://raw.githubusercontent.com/{repository}/{bigbluebutton['ref']}/{_TEMPLATE}"


class TestBigBlueButtonBbbNetIpv6(unittest.TestCase):
    def test_the_detector_finds_an_enabled_ipv6_network(self) -> None:
        self.assertEqual(
            ipv6_network_switches(
                "networks:\n"
                "  bbb-net:\n"
                "    {{ if .Env.BBB_NET_IPV6_SUBNET }}\n"
                "    enable_ipv6: true\n"
                "    {{ end }}\n"
            ),
            ["enable_ipv6: true"],
        )

    def test_the_detector_skips_comments_and_other_keys(self) -> None:
        self.assertEqual(
            ipv6_network_switches(
                "# set enable_ipv6: true for IPv6\n"
                "networks:\n"
                "  bbb-net:\n"
                "    ipam:\n"
                "      config:\n"
                '        - subnet: "10.7.7.0/24"\n'
            ),
            [],
        )

    def test_the_pinned_bbb_docker_keeps_bbb_net_ipv4_only(self) -> None:
        url = _pinned_template_url()
        try:
            response = requests.get(url, timeout=_TIMEOUT_SECONDS)
        except requests.RequestException as exc:
            self._unverified(url, f"{type(exc).__name__}: {exc}")
        if response.status_code == 429 or response.status_code >= 500:
            self._unverified(url, f"HTTP {response.status_code}")
        self.assertEqual(
            response.status_code,
            200,
            f"{url} answered HTTP {response.status_code}; the pinned bbb-docker "
            f"no longer ships {_TEMPLATE} at this path",
        )
        switches = ipv6_network_switches(response.text)
        self.assertEqual(
            switches,
            [],
            f"the pinned bbb-docker renders {', '.join(switches)}, so bbb-net can "
            "carry IPv6 now; set its subnet, verify the role in standard and drop "
            f"ipv6.state unsupported as described in {_TRACKING_ISSUE}",
        )

    def _unverified(self, url: str, reason: str) -> None:
        warning(
            f"{url} was not checked ({reason})",
            title="bbb-docker IPv6 pin unverified",
            file=str(_SERVICES.relative_to(PROJECT_ROOT)),
        )
        raise unittest.SkipTest(f"{url} unverified")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
