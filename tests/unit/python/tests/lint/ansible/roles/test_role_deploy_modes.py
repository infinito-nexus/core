# covers: tests/lint/ansible/roles/test_role_deploy_modes.py utils/modes.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.lint.ansible.roles import test_role_deploy_modes as lint
from utils.cache.yaml import dump_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES


class TestModeProblems(unittest.TestCase):
    def _problems(self, **modes) -> list[str]:
        with tempfile.TemporaryDirectory() as scratch:
            role = Path(scratch) / "web-app-notes"
            services = role / ROLE_FILE_META_SERVICES
            services.parent.mkdir(parents=True)
            declared = {mode: {"enabled": enabled} for mode, enabled in modes.items()}
            services.write_text(
                dump_yaml_str({"notes": {"modes": declared}}), encoding="utf-8"
            )
            return lint._mode_problems(role)

    def test_a_role_that_predates_kubernetes_is_valid(self) -> None:
        self.assertEqual([], self._problems(compose=True, swarm=False))

    def test_a_role_that_leaves_swarm_out_is_reported(self) -> None:
        self.assertEqual(
            ["'notes.modes.swarm.enabled' missing or not a bool"],
            self._problems(compose=True, kubernetes=False),
        )

    def test_a_switch_for_kubernetes_has_to_be_a_bool(self) -> None:
        self.assertEqual(
            ["'notes.modes.kubernetes.enabled' missing or not a bool"],
            self._problems(compose=True, swarm=True, kubernetes="later"),
        )


if __name__ == "__main__":
    unittest.main()
