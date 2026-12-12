from __future__ import annotations

import copy
import ipaddress
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.env.handlers.infinito.target_ip import address_in
from utils.env.parser import parse_static_env
from utils.roles.mapping import ROLE_FILE_META_VARIANTS

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
TARGET_SUBNETS = ("INFINITO_SUBNET", "INFINITO_SWARM_LAB_SUBNET")


def _workspaces(variant: dict) -> dict:
    return ((variant.get("services") or {}).get("semaphore") or {}).get(
        "workspaces"
    ) or {}


def shared_target_rounds(variants: list) -> list[int]:
    """Args:
        variants: the entries of the role's ``meta/variants.yml``.

    Returns:
        The index of every variant that runs a workspace suite, since every
        suite opens its workspaces at the shared target.
    """
    return [
        index
        for index, variant in enumerate(variants)
        if _workspaces(variant).get("suites")
    ]


def uncovered_targets(variants: list, env: dict[str, str]) -> list[str]:
    """Args:
        variants: the entries of the role's ``meta/variants.yml``.
        env: the static env of ``default.env``.

    Returns:
        One message per round listing workspaces at the shared target whose
        private_targets miss the address the target takes on the compose stack
        network or on the swarm lab network.
    """
    findings = []
    for index in shared_target_rounds(variants):
        networks = [
            ipaddress.ip_network(network, strict=False)
            for network in _workspaces(variants[index]).get("private_targets") or []
        ]
        for key in TARGET_SUBNETS:
            address = ipaddress.ip_address(address_in(env[key]))
            if not any(address in network for network in networks):
                findings.append(
                    f"V{index + 1} private_targets miss the shared target {address} of {key}"
                )
    return findings


class TestSharedTargetIsPrivateTarget(unittest.TestCase):
    def setUp(self):
        self.variants = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_VARIANTS)))
        self.env = parse_static_env(PROJECT_ROOT / "default.env")

    def test_every_shared_target_round_accepts_the_target_in_compose_and_swarm(self):
        self.assertNotEqual(shared_target_rounds(self.variants), [])
        self.assertEqual(uncovered_targets(self.variants, self.env), [])

    def test_a_worktree_slot_target_is_accepted_in_compose_and_swarm(self):
        for slot in (1, 7, 42):
            env = {
                **self.env,
                "INFINITO_SUBNET": f"172.30.{slot}.0/24",
                "INFINITO_SWARM_LAB_SUBNET": f"10.160.{slot}.0/24",
            }
            with self.subTest(slot=slot):
                self.assertEqual(uncovered_targets(self.variants, env), [])

    def test_negative_control_a_round_without_the_lab_network_is_reported(self):
        variants = copy.deepcopy(self.variants)
        index = shared_target_rounds(variants)[0]
        workspaces = _workspaces(variants[index])
        compose = ipaddress.ip_address(address_in(self.env["INFINITO_SUBNET"]))
        workspaces["private_targets"] = [
            network
            for network in workspaces["private_targets"]
            if compose in ipaddress.ip_network(network, strict=False)
        ]
        self.assertEqual(
            [
                finding.rsplit(" ", 1)[-1]
                for finding in uncovered_targets(variants, self.env)
            ],
            ["INFINITO_SWARM_LAB_SUBNET"],
        )


if __name__ == "__main__":
    unittest.main()
