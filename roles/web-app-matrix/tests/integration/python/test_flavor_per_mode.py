# covers: roles/web-app-matrix/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest

from ansible.template import trust_as_template

from tests.integration.infrastructure.kubernetes import _render
from utils.cache.yaml import load_yaml_any
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = "web-app-matrix"
HOME = _render.ROLES / ROLE


def _refused(mode: str, flavor: str) -> bool:
    """
    Args:
        mode: the deployment mode.
        flavor: the flavor of the inventory.

    Returns:
        Whether a check at the start of the role stops the deploy over the flavor.
    """
    templar = _render._templar(ROLE, 2, mode)
    templar.available_variables = {
        **templar.available_variables,
        "matrix_flavor": flavor,
    }

    def hold(conditions: list) -> bool:
        trusted = (trust_as_template(str(condition)) for condition in conditions)
        return all(map(templar.evaluate_conditional, trusted))

    for task in load_yaml_any(str(HOME / "tasks/00_core.yml")):
        that = (task.get("ansible.builtin.assert") or {}).get("that", ())
        about = [line for line in that if line.startswith("matrix_flavor ")]
        runs = hold([task["when"]] if "when" in task else [])
        if runs and not hold(about):
            return True
    return False


class TestFlavorPerMode(unittest.TestCase):
    def test_the_default_flavor_is_one_that_the_mode_can_run(self) -> None:
        declared = load_yaml_any(str(HOME / ROLE_FILE_META_SERVICES))
        given = trust_as_template(declared["matrix"]["flavor"])
        for mode, flavor in (
            (COMPOSE, "ansible"),
            (SWARM, "ansible"),
            (KUBERNETES, "compose"),
        ):
            with self.subTest(mode=mode):
                templar = _render._templar(ROLE, 2, mode)
                self.assertEqual(templar.template(given), flavor)
                self.assertFalse(_refused(mode, flavor))

    def test_only_kubernetes_refuses_the_ansible_flavor(self) -> None:
        self.assertTrue(_refused(KUBERNETES, "ansible"))
        self.assertFalse(_refused(COMPOSE, "ansible"))
        self.assertFalse(_refused(SWARM, "ansible"))

    def test_every_mode_accepts_the_compose_flavor(self) -> None:
        for mode in (COMPOSE, SWARM, KUBERNETES):
            with self.subTest(mode=mode):
                self.assertFalse(_refused(mode, "compose"))


if __name__ == "__main__":
    unittest.main()
