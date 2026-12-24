import unittest

from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_ROLE = PROJECT_ROOT / "roles" / "svc-virt-showroom"
_SUBNET = "10.192.245.0/24"
_SUBNET6 = "fd3f:6fa1:8374:f5::/64"


def _forward_args(subnets: list[str]) -> list[str]:
    declared = load_yaml_any(str(_ROLE / ROLE_FILE_VARS_MAIN))
    env = NativeEnvironment(undefined=StrictUndefined)
    return env.from_string(declared["SHOWROOM_FORWARD_ARGS"]).render(
        SHOWROOM_BRIDGE="showroombr0", SHOWROOM_SUBNETS=subnets
    )


class TestForwardArgs(unittest.TestCase):
    def test_an_ipv4_bridge_keeps_the_command_of_main(self):
        self.assertEqual(["showroombr0"], _forward_args([_SUBNET]))

    def test_a_dual_stack_bridge_adds_the_ipv6_rules(self):
        self.assertEqual(
            ["showroombr0", "ip6tables"], _forward_args([_SUBNET, _SUBNET6])
        )


if __name__ == "__main__":
    unittest.main()
