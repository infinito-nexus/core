import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.modes import (
    COMPOSE,
    HOST,
    KUBERNETES,
    MODES,
    OPT_IN_MODES,
    STACK_MODES,
    SWARM,
    require_arm,
    require_stack_mode,
)

DEFINITION = PROJECT_ROOT / "group_vars/all/18_swarm.yml"


def resolve(name: str, groups: dict[str, list[str]], host: str) -> object:
    """
    Args:
        name: a variable of the mode definition.
        groups: the inventory groups.
        host: the host that evaluates it.

    Returns:
        The variable as that host resolves it.
    """
    definition = {
        key: trust_as_template(value) if isinstance(value, str) else value
        for key, value in load_yaml_any(str(DEFINITION)).items()
    }
    variables = {**definition, "groups": groups, "inventory_hostname": host}
    return Templar(loader=DataLoader(), variables=variables).template(definition[name])


class TestTheModeSet(unittest.TestCase):
    def test_host_is_a_mode_without_a_stack(self) -> None:
        self.assertEqual((*STACK_MODES, HOST), MODES)

    def test_only_kubernetes_is_opt_in(self) -> None:
        self.assertEqual(frozenset({KUBERNETES}), OPT_IN_MODES)


class TestGuards(unittest.TestCase):
    def test_a_known_mode_passes_stripped(self) -> None:
        self.assertEqual(SWARM, require_stack_mode(" swarm\n"))

    def test_an_unknown_mode_is_refused_by_name(self) -> None:
        with self.assertRaisesRegex(ValueError, "'swram'"):
            require_stack_mode("swram")

    def test_a_missing_branch_names_the_caller_and_the_mode(self) -> None:
        with self.assertRaisesRegex(ValueError, "proxy_pass.*'kubernetes'"):
            require_arm(KUBERNETES, (COMPOSE, SWARM), "proxy_pass")


class TestTheInventoryDecides(unittest.TestCase):
    def test_one_host_is_compose(self) -> None:
        self.assertEqual(COMPOSE, resolve("DEPLOYMENT_MODE", {}, "h1"))

    def test_several_swarm_nodes_are_swarm(self) -> None:
        groups = {"svc-swarm-node": ["m1", "w1"], "svc-swarm-manager": ["m1"]}
        self.assertEqual(SWARM, resolve("DEPLOYMENT_MODE", groups, "w1"))
        self.assertEqual("m1", resolve("STACK_HOST", groups, "w1"))

    def test_a_k3s_member_is_kubernetes_and_the_first_server_is_the_api_host(
        self,
    ) -> None:
        groups = {"svc-k3s-member": ["s1", "s2", "a1"], "svc-k3s-server": ["s1", "s2"]}
        self.assertEqual(KUBERNETES, resolve("DEPLOYMENT_MODE", groups, "a1"))
        self.assertEqual("s1", resolve("STACK_HOST", groups, "a1"))

    def test_an_existing_cluster_is_kubernetes_through_its_api_host(self) -> None:
        groups = {"svc-k8s-api": ["ops"]}
        self.assertEqual(KUBERNETES, resolve("DEPLOYMENT_MODE", groups, "ops"))
        self.assertEqual("ops", resolve("STACK_HOST", groups, "ops"))


if __name__ == "__main__":
    unittest.main()
