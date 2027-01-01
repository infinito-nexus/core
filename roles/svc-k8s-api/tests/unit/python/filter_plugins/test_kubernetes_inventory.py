# covers: roles/svc-k8s-api/filter_plugins/kubernetes_inventory.py utils/kubernetes/ranges.py
from __future__ import annotations

import importlib.util
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from typing import Any

from utils import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

_SPEC = importlib.util.spec_from_file_location(
    "svc_k8s_api_kubernetes_inventory",
    str(PROJECT_ROOT / "roles/svc-k8s-api/filter_plugins/kubernetes_inventory.py"),
)
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

ROLE = "web-app-x"
PULLED = "services:\n  app:\n    image: app:1\n"
BUILT = "services:\n  app:\n    build:\n      context: .\n"
SHARED = "services:\n  app:\n    {{ lookup('template', 'roles/x/build.yml.j2') }}\n"
SOMETIMES = "services:\n  app:\n{% if extra %}\n    build: {context: .}\n{% endif %}\n"
VALUES = {"NETWORK_KUBERNETES_POD_CIDR": "10.42.0.0/16"}


class TestInventoryGaps(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        patched = mock.patch.object(_MOD, "PROJECT_ROOT", self.root)
        patched.start()
        self.addCleanup(patched.stop)

    def _gaps(
        self,
        template: str = PULLED,
        service: dict[str, Any] | None = None,
        registry: str = "",
        values: dict[str, Any] | None = None,
    ) -> list[str]:
        path = self.root / "roles" / ROLE / ROLE_FILE_TEMPL_COMPOSE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(template)
        applications = {ROLE: {"services": {"app": service or {}}}}
        return _MOD.kubernetes_inventory_gaps(
            [ROLE], applications, registry, VALUES if values is None else values
        )

    def test_a_complete_inventory_has_no_gap(self) -> None:
        self.assertEqual([], self._gaps())

    def test_a_range_beside_the_closed_ones_is_named(self) -> None:
        pods, services = "10.128.0.0/14", "172.30.0.0/16"
        for closed, left_out in (
            ([pods, services, "192.0.2.0/24"], []),
            (["10.0.0.0/8", "172.16.0.0/12"], []),
            (["10.128.0.0/16", services], [pods]),
            (["192.0.2.0/24"], [pods, services]),
        ):
            with self.subTest(closed=closed):
                lines = _MOD.kubernetes_ranges_left_out(
                    closed, {"the pods": pods, "the Services": services}
                )
                self.assertEqual(len(left_out), len(lines), lines)
                for address, line in zip(left_out, lines, strict=True):
                    self.assertIn(f"CLOSED_CIDRS leaves out {address}, the", line)

    def test_a_range_nobody_set_is_named_once_only(self) -> None:
        self.assertEqual([], _MOD.kubernetes_ranges_left_out([], {"the pods": "x"}))
        self.assertEqual(
            [], _MOD.kubernetes_ranges_left_out(["10.0.0.0/8"], {"the pods": ""})
        )

    def test_every_value_that_is_not_set_is_named(self) -> None:
        lines = self._gaps(values={"FIRST": "", "SECOND": [], "THIRD": "x"})
        self.assertEqual(
            ["FIRST is not set in the inventory", "SECOND is not set in the inventory"],
            lines,
        )

    def test_an_exception_for_root_is_named_with_its_file(self) -> None:
        rights = {"user": "0", "exception": {"reason": "binds the network"}}
        (line,) = self._gaps(service={"rights": rights})
        self.assertIn(f"{ROLE}: service 'app' runs as root", line)
        self.assertIn(f"roles/{ROLE}/{ROLE_FILE_META_SERVICES}", line)
        self.assertTrue(line.endswith("take the app out of the inventory"), line)

    def test_an_account_of_an_app_is_named_with_its_file(self) -> None:
        (line,) = self._gaps(
            service={"rights": {"account": {"name": "caller", "reason": "it asks"}}}
        )
        self.assertIn(f"{ROLE}: service 'app' calls the API", line)
        self.assertIn("'caller'", line)
        self.assertIn(f"roles/{ROLE}/{ROLE_FILE_META_SERVICES}", line)

    def test_an_app_of_the_sandbox_needs_its_runtime_whatever_its_switch(self) -> None:
        applications = {
            "web-app-on": {"services": {"kata": {"enabled": True}}},
            "web-app-off": {"services": {"kata": {"enabled": False}}},
            "web-app-without": {"services": {}},
        }
        self.assertEqual(
            {"sandbox": ["web-app-off", "web-app-on"]},
            _MOD.kubernetes_runtimes(sorted(applications), applications, "sandbox"),
        )
        self.assertEqual(
            {}, _MOD.kubernetes_runtimes(["web-app-without"], applications, "sandbox")
        )

    def test_rights_that_are_wrong_are_named(self) -> None:
        (line,) = self._gaps(service={"rights": {"user": "root"}})
        self.assertIn("rights.user must be numbers", line)

    def test_a_role_that_builds_needs_a_registry(self) -> None:
        cases = {
            "by its template": {"template": BUILT},
            "by the block all roles share": {"template": SHARED},
            "by its meta": {"service": {"custom": True}},
        }
        for name, case in cases.items():
            with self.subTest(name):
                (line,) = self._gaps(**case)
                self.assertIn(f"{ROLE} builds its own image, and KUBERNETES_REG", line)
                self.assertEqual([], self._gaps(**case, registry="images.example"))

    def test_a_build_below_a_condition_is_no_proof(self) -> None:
        self.assertEqual([], self._gaps(SOMETIMES))
        self.assertEqual([], self._gaps(service={"custom": True, "enabled": False}))

    def test_all_gaps_stand_in_one_list(self) -> None:
        rights = {"user": "0", "exception": {"reason": "binds the network"}}
        lines = self._gaps(BUILT, {"rights": rights}, values={"FIRST": ""})
        self.assertEqual(3, len(lines), lines)


if __name__ == "__main__":
    unittest.main()
