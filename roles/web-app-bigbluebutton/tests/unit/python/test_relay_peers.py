"""The relay BigBlueButton starts for itself reaches public addresses only."""

from __future__ import annotations

import shlex
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar
from jinja2 import ChainableUndefined, Environment, select_autoescape

from tests.utils.role.coturn import is_denied
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-bigbluebutton"
NETWORKS = PROJECT_ROOT / "group_vars/all/08_networks.yml"


def _relay_command(*, local: bool) -> str:
    """The arguments of the role's own relay, empty when it starts none.

    Args:
        local: whether the role runs a relay of its own.
    """
    loader = DataLoader()
    declared = {
        **loader.load_from_file(str(NETWORKS), trusted_as_template=True),
        **loader.load_from_file(
            str(ROLE / ROLE_FILE_VARS_MAIN), trusted_as_template=True
        ),
    }
    ranges = Templar(loader=loader, variables=declared).template(
        declared["BBB_DENIED_PEER_RANGES"]
    )
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=ChainableUndefined,
        trim_blocks=True,
    )
    env.filters["bool"] = bool
    env.globals["lookup"] = lambda *_args, **_kwargs: ""
    rendered = env.from_string(
        read_text(str(ROLE / "templates/compose.override.yml.j2"))
    ).render(BBB_COTURN_LOCAL_ENABLED=local, BBB_DENIED_PEER_RANGES=ranges)
    services = load_yaml_str(rendered)["services"]
    return services["coturn"]["command"] if "coturn" in services else ""


class TestOwnRelay(unittest.TestCase):
    def test_no_internal_address_is_reached(self) -> None:
        command = _relay_command(local=True)
        for peer in ("127.0.0.1", "10.7.7.1", "169.254.169.254", "::1", "fd00::1"):
            with self.subTest(peer=peer):
                self.assertTrue(is_denied(command, peer))

    def test_public_addresses_stay_open(self) -> None:
        command = _relay_command(local=True)
        for peer in ("198.51.100.20", "2606:4700:4700::1111"):
            with self.subTest(peer=peer):
                self.assertFalse(is_denied(command, peer))

    def test_tcp_is_not_relayed(self) -> None:
        self.assertIn(
            "--no-tcp-relay",
            shlex.split(_relay_command(local=True)),
            "a TCP relay would reach the control ports of the media server",
        )

    def test_a_shared_relay_replaces_it(self) -> None:
        self.assertEqual(_relay_command(local=False), "")


if __name__ == "__main__":
    unittest.main()
