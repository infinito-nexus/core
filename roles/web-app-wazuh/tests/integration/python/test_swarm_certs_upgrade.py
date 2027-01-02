# covers: roles/web-app-wazuh/** roles/sys-svc-compose/handlers/** group_vars/** plugins/** utils/** tests/utils/**
from __future__ import annotations

import filecmp
import hashlib
import shutil
import unittest

from tests.utils.wazuh.certs import ROLE, STACK, CertsPlay, Outcome
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

VERSION = load_yaml_any(str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES))[
    "manager"
]["version"]
MAJOR = int(VERSION.split(".")[0])
GROUPED = ("service", "stack", "network")


def _verbs(outcome: Outcome) -> list[str]:
    """
    Args:
        outcome: what a play left.

    Returns:
        The verb of every call of the container program, behind its group.
    """
    return [" ".join(call[: 2 if call[0] in GROUPED else 1]) for call in outcome.calls]


class TestSwarmCertsUpgrade(CertsPlay, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.swarm()
        self.marker = self.instance / "certs.complete"
        self.authority = self.certs / "root-ca.pem"

    def _running_with(self, marker: str) -> None:
        """
        Args:
            marker: what the marker of the running stack reads, empty for none.
        """
        self.running({STACK: ["service-1"]})
        self.authority.write_text("old")
        self.marker.unlink(missing_ok=True)
        if marker:
            self.marker.write_text(f"{marker}\n")

    def _recorded(self) -> str:
        listed = read_text(str(self.instance / "certs.list"))
        return f"{hashlib.sha256(listed.encode()).hexdigest()} {VERSION}\n"

    def test_a_major_upgrade_removes_the_old_stack_before_it_issues_certs(self) -> None:
        self._running_with(f"0a1b {MAJOR - 1}.14")
        outcome = self.play("issue")
        self.assertTrue(outcome.green, outcome.output)
        self.assertEqual(
            ["service ls", "stack rm", "ps", "ps", "network ls", "pull", "ps", "run"],
            _verbs(outcome),
        )
        self.assertEqual(["compose-up"], outcome.handlers)
        self.assertNotEqual("old", read_text(str(self.authority)))
        self.assertEqual(self._recorded(), read_text(str(self.marker)))
        copy = self.instance / f"certs-{MAJOR - 1}.14" / "root-ca.pem"
        self.assertEqual("old", read_text(str(copy)))

    def test_any_other_stale_marker_leaves_the_running_stack_and_its_certs(
        self,
    ) -> None:
        for name, marker in (
            ("unmarked", ""),
            ("versionless", "0a1b"),
            ("unreadable", f"0a1b v{MAJOR - 1}"),
            ("newer", f"0a1b {MAJOR + 1}.0.0"),
        ):
            with self.subTest(name):
                self._running_with(marker)
                outcome = self.play("issue")
                self.assertFalse(outcome.green, outcome.output)
                self.assertEqual(["service ls"], _verbs(outcome))
                self.assertEqual("old", read_text(str(self.authority)))

    def test_a_stack_of_the_same_major_version_keeps_running_through_a_renewal(
        self,
    ) -> None:
        self._running_with(f"0a1b {MAJOR}.0.0")
        outcome = self.play("issue")
        self.assertTrue(outcome.green, outcome.output)
        self.assertEqual(["service ls", "pull", "ps", "run"], _verbs(outcome))
        self.assertEqual(["container-recreate"], outcome.handlers)
        self.assertNotEqual("old", read_text(str(self.authority)))
        self.assertEqual(self._recorded(), read_text(str(self.marker)))

    def test_current_certs_change_nothing(self) -> None:
        self.assertEqual(["compose-up"], self.handlers_after("issue"))
        self.restarted()
        self.running({STACK: ["service-1"]})
        held = shutil.copy(self.authority, self.work / "held.pem")
        self.assertEqual([], self.handlers_after("issue"))
        self.assertTrue(filecmp.cmp(held, self.authority, shallow=False))


if __name__ == "__main__":
    unittest.main()
