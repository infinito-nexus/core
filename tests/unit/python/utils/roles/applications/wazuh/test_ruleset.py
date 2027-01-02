# covers: utils/roles/applications/wazuh/ruleset.py utils/roles/applications/wazuh/monitoring.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.roles.applications.wazuh.ruleset import (
    image_powers,
    unit_name,
    watched_applications,
)
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE


def deployed(unit: str) -> str:
    return f"{unit}.1.0.example.service"


class TestWatchedApplications(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles = Path(tmp.name)

    def role(self, name: str) -> None:
        compose = self.roles / name / ROLE_FILE_TEMPL_COMPOSE
        compose.parent.mkdir(parents=True)
        compose.write_text("services: {}\n")

    def watched(self, flavor: str = "", **contracts: object) -> list[dict]:
        """
        Args:
            flavor: the flavor every role runs in.
            contracts: what each role declares, with ``_`` for ``-``.
        """
        declared = {name.replace("_", "-"): value for name, value in contracts.items()}
        for name in declared:
            (self.roles / name).mkdir(exist_ok=True)
        return watched_applications(
            ["svc-swarm-manager", *declared],
            declared.get,
            self.roles,
            "events",
            deployed=deployed,
            flavor_of=lambda _role: flavor,
        )

    def test_an_application_with_a_container_needs_no_setting_of_its_own(self) -> None:
        self.role("web-app-new")
        self.assertEqual(
            [
                {
                    "application": "web-app-new",
                    "log": "stdout",
                    "unit": "",
                    "profile": "events",
                }
            ],
            self.watched(web_app_new=None),
        )

    def test_a_role_without_container_and_contract_is_not_read(self) -> None:
        self.assertEqual([], self.watched(svc_opt_swapfile=None))

    def test_what_a_role_declares_wins(self) -> None:
        self.role("web-app-chat")
        found = self.watched(
            svc_swarm_node=None,
            web_app_chat={"log": "stdout", "profile": "full"},
            web_svc_html={"log": "proxy", "profile": "full"},
            svc_net_mesh={"log": "unit:wg-quick@mesh.service", "profile": "full"},
            svc_bkp_daily={"log": "unit:svc-bkp-daily", "profile": "full"},
            svc_stack={"log": "none", "profile": "full"},
        )
        self.assertEqual(
            {
                "web-app-chat": ("stdout", "", "full"),
                "web-svc-html": ("proxy", "", "full"),
                "svc-net-mesh": ("unit", "wg-quick@mesh.service", "full"),
                "svc-bkp-daily": (
                    "unit",
                    "svc-bkp-daily.1.0.example.service",
                    "full",
                ),
            },
            {
                one["application"]: (one["log"], one["unit"], one["profile"])
                for one in found
            },
        )

    def test_the_inventory_can_change_one_key_of_a_role_that_declares_none(
        self,
    ) -> None:
        self.role("web-app-chat")
        (found,) = self.watched(web_app_chat={"profile": "full"})
        self.assertEqual(("stdout", "full"), (found["log"], found["profile"]))

    def test_wazuh_and_the_roles_of_the_host_are_left_out(self) -> None:
        for name in ("web-app-wazuh", "sys-svc-log-collector"):
            self.role(name)
        self.assertEqual(
            [], self.watched(web_app_wazuh=None, sys_svc_log_collector=None)
        )

    def test_a_value_nobody_knows_is_refused_by_name(self) -> None:
        self.role("web-app-chat")
        for contract in ({"profile": "event"}, {"log": "file"}, {"profile": None}, []):
            with (
                self.subTest(contract=contract),
                self.assertRaisesRegex(ValueError, "web-app-chat: monitoring"),
            ):
                self.watched(web_app_chat=contract)

    def test_a_unit_keeps_the_kind_it_names(self) -> None:
        self.assertEqual("a.service", unit_name("unit:a.service", deployed))
        self.assertEqual("b.scope", unit_name("unit:b.scope", deployed))
        self.assertEqual("", unit_name("proxy", deployed))

    def test_the_flavor_the_role_runs_in_chooses_the_unit(self) -> None:
        log = {"kernel": "unit:in-kernel.service", "user": "unit:in-user.service"}
        for flavor in ("kernel", "user"):
            with self.subTest(flavor=flavor):
                (found,) = self.watched(flavor, svc_storage_demo={"log": log})
                self.assertEqual(f"in-{flavor}.service", found["unit"])
        with self.assertRaisesRegex(ValueError, "svc-storage-demo: .*'other'"):
            self.watched("other", svc_storage_demo={"log": log})


class TestImagePowers(unittest.TestCase):
    def test_only_a_container_of_the_platform_is_known_by_its_image(self) -> None:
        services = {
            "sys-ctl-hlth-scanner": {
                "scanner": {"image": "example.org/scanner", "version": "1"},
                "local": {"enabled": True},
                "retries": 3,
            },
            "web-app-chat": {"chat": {"image": "example.org/chat"}},
        }
        powers = {"sys-ctl-hlth-scanner": ["container-socket"], "web-app-chat": ["x"]}
        self.assertEqual(
            {"example.org/scanner": ["container-socket"]},
            image_powers(powers, services.get),
        )


if __name__ == "__main__":
    unittest.main()
