from __future__ import annotations

import re
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.meta.port_bands import load_port_bands
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

from . import PROJECT_ROOT
from . import test_per_node_torrc as per_node
from .test_egress_route import _egress, chain, render

ROLE = PROJECT_ROOT / "roles/svc-net-tor"
DOCKERFILE = ROLE / "files/Dockerfile"
ENTRYPOINT = ROLE / "files/shell/entrypoint.sh"
COMPOSE = ROLE / ROLE_FILE_TEMPL_COMPOSE
TORRC = ROLE / "templates/torrc.j2"
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
TOR = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["tor"]
CHUTNEY = TOR["chutney"]
LOOPBACK = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/08_networks.yml"))[
    "NETWORK_LOOPBACK_IPV4"
]
EPHEMERAL_START = 32768
_BUILD_ARG = re.compile(r'^\s+(TOR_\w+):\s+"\{\{ (\w+) \}\}"$', re.MULTILINE)
_DOCKER_ARG = re.compile(r"^ARG (\w+)$", re.MULTILINE)
_INCLUDE = re.compile(r"^%include (\S+)$", re.MULTILINE)
_SPOOF_RULE = re.compile(
    r"^fib saddr \. iif oif missing (?P<protocol>tcp|udp) dport \{ (?P<ports>.+) \} drop$"
)


def _evaluate(name: str, swarm: bool = True, **variables):
    return per_node.evaluate(
        VARS[name],
        **per_node.play_context("manager-1", "manager-1", swarm),
        TOR_CHUTNEY_BASES=CHUTNEY["port_bases"],
        TOR_CHUTNEY_PORT_SPAN=CHUTNEY["port_span"],
        NETWORK_LOOPBACK_IPV4=LOOPBACK,
        **variables,
    )


def _windows() -> list[range]:
    return [
        range(base, base + CHUTNEY["port_span"])
        for base in CHUTNEY["port_bases"].values()
    ]


def _overlaps(window: range, start: int, end: int) -> bool:
    return window.start <= end and start < window.stop


def _guard(flavor: str, routes: bool) -> list[str]:
    window = _evaluate("TOR_CHUTNEY_PORT_RANGE")
    ports = _evaluate(
        "TOR_CHUTNEY_GUARDED_PORTS", TOR_FLAVOR=flavor, TOR_CHUTNEY_PORT_RANGE=window
    )
    ruleset = render(
        "nftables.conf.j2",
        "onion",
        _egress(),
        TOR_NODE_ROUTES=routes,
        TOR_CHUTNEY_GUARDED_PORTS=ports,
    )
    return chain(ruleset, "guard")


class TestChutneyClusterNet(unittest.TestCase):
    def test_the_image_bakes_the_net_and_every_node_runs_it(self) -> None:
        dockerfile = read_text(str(DOCKERFILE))
        self.assertIn("COPY chutney.sh ${TOR_CHUTNEY_SCRIPT_PATH}", dockerfile)
        self.assertRegex(
            dockerfile,
            r'"\$\{TOR_CHUTNEY_SCRIPT_PATH\}" build /opt/chutney "\$\{TOR_CHUTNEY_NET\}" '
            r'\\\s+"\$\{TOR_CHUTNEY_ADDRESS\}" "\$\{TOR_CHUTNEY_PORT_BASES\}" '
            r'"\$\{TOR_CHUTNEY_PORT_SPAN\}"',
        )
        for name in ("TOR_CHUTNEY_ADDRESS", "TOR_CHUTNEY_SCRIPT_PATH"):
            with self.subTest(env=name):
                self.assertIn(f"ENV {name}=${{{name}}}", dockerfile)
        (include,) = _INCLUDE.findall(read_text(str(TORRC)))
        self.assertIn(
            f'"${{TOR_CHUTNEY_SCRIPT_PATH}}" run /opt/chutney '
            f'"${{TOR_CHUTNEY_ADDRESS}}" {include}\n',
            read_text(str(ENTRYPOINT)),
        )

    def test_the_compose_build_passes_exactly_the_args_the_image_declares(
        self,
    ) -> None:
        passed = dict(_BUILD_ARG.findall(read_text(str(COMPOSE))))
        self.assertEqual(
            set(passed), set(_DOCKER_ARG.findall(read_text(str(DOCKERFILE))))
        )
        chutney = {arg: var for arg, var in passed.items() if "CHUTNEY" in arg}
        self.assertEqual(len(chutney), 5)
        for arg, var in chutney.items():
            with self.subTest(arg=arg):
                self.assertEqual(var, arg)
                self.assertIn(var, VARS)

    def test_the_net_listens_on_the_stack_host_in_swarm_and_loopback_in_compose(
        self,
    ) -> None:
        self.assertEqual(
            _evaluate("TOR_CHUTNEY_ADDRESS"), per_node.ADDRESSES["manager-1"]
        )
        self.assertEqual(_evaluate("TOR_CHUTNEY_ADDRESS", swarm=False), LOOPBACK)

    def test_the_port_block_clears_every_band_and_the_tor_listeners(self) -> None:
        windows = _windows()
        bands = [
            (f"{scope}.{category}", band)
            for scope, categories in load_port_bands().items()
            for category, band in categories.items()
        ]
        for index, window in enumerate(windows):
            with self.subTest(window=window):
                for other in windows[index + 1 :]:
                    self.assertFalse(_overlaps(window, other.start, other.stop - 1))
                self.assertLess(window.stop, EPHEMERAL_START)
                for name, band in bands:
                    self.assertFalse(
                        _overlaps(window, band["start"], band["end"]), name
                    )
                for port in TOR["ports"]["local"].values():
                    self.assertNotIn(port, window)
        start, end = map(int, _evaluate("TOR_CHUTNEY_PORT_RANGE").split("-"))
        self.assertEqual(
            set(range(start, end + 1)), {port for w in windows for port in w}
        )

    def test_every_node_admits_only_internal_sources_to_the_chutney_ports(
        self,
    ) -> None:
        window = _evaluate("TOR_CHUTNEY_PORT_RANGE")
        for routes in (True, False):
            with self.subTest(routes=routes):
                guard = _guard("chutney", routes)
                for protocol in ("tcp", "udp"):
                    self.assertIn(
                        f"ip saddr != @internal {protocol} dport {window} drop", guard
                    )
                    (spoofed,) = [
                        match["ports"].split(", ")
                        for match in map(_SPOOF_RULE.match, guard)
                        if match is not None and match["protocol"] == protocol
                    ]
                    self.assertIn(window, spoofed)
                public = _guard("public", routes)
                self.assertFalse([rule for rule in public if window in rule])


if __name__ == "__main__":
    unittest.main()
