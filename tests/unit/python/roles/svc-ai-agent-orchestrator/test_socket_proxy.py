from __future__ import annotations

import re
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_TEMPL_COMPOSE

ROLE = PROJECT_ROOT / "roles" / "svc-ai-agent-orchestrator"
COMPOSE = ROLE / ROLE_FILE_TEMPL_COMPOSE
VOLUMES = ROLE / ROLE_FILE_META_VOLUMES
PROXY_BLOCK = "{% set service_name = 'socket-proxy' %}"
COMMAND_ITEM = re.compile(r"\s+- ['\"]-")
LANE = "infinito-infra-runner"
LANE_READS = (f"/containers/{LANE}/stats", f"/v1.47/containers/{LANE}/stats")
REFUSED_READS = (
    "/containers/other-runner/stats",
    f"/containers/{LANE}-2/stats",
    f"/containers/{LANE}/json",
    "/containers/json",
    f"/containers/{LANE}/top",
    f"/containers/{LANE}/logs",
    f"/containers/{LANE}/archive",
    f"/containers/{LANE}/stats/extra",
    "/info",
    "/secrets",
)
HOST_SOCKET = "/var/run/docker.sock"


def _proxy_flags(template: str, lane: str) -> dict[str, str]:
    """Args:
        template: text of the role's compose template.
        lane: the lane container the deploy names.

    Returns:
        Every ``-name=value`` flag of the socket proxy's command as compose
        receives it, with the compose ``$$`` escape resolved.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["regex_escape"] = re.escape
    block = template.split(PROXY_BLOCK, 1)[1]
    flags = {}
    for line in block.splitlines():
        if not COMMAND_ITEM.match(line):
            continue
        rendered = env.from_string(line).render(
            AGENT_ORCHESTRATOR_LANE_CONTAINER=lane,
            AGENT_ORCHESTRATOR_ENGINE_SOCKET="/run/orchestrator-engine/engine.sock",
        )
        (item,) = load_yaml_str(rendered)
        name, _, value = item.removeprefix("-").partition("=")
        flags[name] = value.replace("$$", "$")
    return flags


def _allowed_methods(flags: dict[str, str]) -> set[str]:
    """Args:
        flags: the socket proxy's flags.

    Returns:
        Every HTTP method an ``-allow<METHOD>`` flag lets through.
    """
    return {
        name.removeprefix("allow")
        for name in flags
        if name.startswith("allow") and name.removeprefix("allow").isupper()
    }


def _readable(flags: dict[str, str], paths: tuple[str, ...]) -> list[str]:
    """Args:
        flags: the socket proxy's flags.
        paths: engine API paths to try.

    Returns:
        The paths the ``-allowGET`` expression lets through.
    """
    allowed = re.compile(flags["allowGET"])
    return [path for path in paths if allowed.fullmatch(path)]


def _host_socket_services(volumes: str) -> set[str]:
    """Args:
        volumes: text of the role's volumes file.

    Returns:
        Every service the host's engine socket is mounted into.
    """
    return {
        mount["service"]
        for volume in load_yaml_str(volumes).values()
        if volume.get("source") == HOST_SOCKET
        for mount in volume["mounts"]
    }


class TestSocketProxyIsReadOnly(unittest.TestCase):
    def setUp(self) -> None:
        self.template = read_text(str(COMPOSE))
        self.volumes = read_text(str(VOLUMES))

    def test_the_proxy_lets_through_no_write_verb(self) -> None:
        self.assertEqual(_allowed_methods(_proxy_flags(self.template, LANE)), {"GET"})

    def test_a_planted_write_verb_is_reported(self) -> None:
        planted = self.template.replace(
            '"-allowhealthcheck"',
            '"-allowhealthcheck"\n      - "-allowPOST=^/containers/create$$"',
        )
        self.assertIn("POST", _allowed_methods(_proxy_flags(planted, LANE)))

    def test_the_proxy_reads_the_lane_stats_and_nothing_else(self) -> None:
        flags = _proxy_flags(self.template, LANE)
        self.assertEqual(_readable(flags, LANE_READS), list(LANE_READS))
        self.assertEqual(_readable(flags, REFUSED_READS), [])

    def test_a_widened_read_list_is_reported(self) -> None:
        planted = re.sub(
            r"/containers/\{\{[^}]+\}\}/", "/containers/[^/]+/", self.template
        )
        self.assertEqual(
            _readable(_proxy_flags(planted, LANE), REFUSED_READS),
            ["/containers/other-runner/stats", f"/containers/{LANE}-2/stats"],
        )

    def test_the_lane_name_is_matched_literally(self) -> None:
        flags = _proxy_flags(self.template, "lane.1")
        self.assertEqual(_readable(flags, ("/containers/laneX1/stats",)), [])

    def test_an_unescaped_lane_name_is_reported(self) -> None:
        planted = self.template.replace(" | regex_escape", "")
        flags = _proxy_flags(planted, "lane.1")
        self.assertEqual(
            _readable(flags, ("/containers/laneX1/stats",)),
            ["/containers/laneX1/stats"],
        )

    def test_only_the_proxy_mounts_the_host_engine_socket(self) -> None:
        self.assertEqual(_host_socket_services(self.volumes), {"socket-proxy"})

    def test_a_host_socket_in_the_orchestrator_is_reported(self) -> None:
        planted = self.volumes.replace(
            "    - service: socket-proxy\n      target: /var/run/docker.sock",
            "    - service: socket-proxy\n      target: /var/run/docker.sock\n"
            "    - service: agent-orchestrator\n      target: /var/run/docker.sock",
        )
        self.assertIn("agent-orchestrator", _host_socket_services(planted))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
