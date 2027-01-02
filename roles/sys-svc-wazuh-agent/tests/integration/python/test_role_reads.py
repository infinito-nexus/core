# covers: roles/sys-svc-wazuh-agent/** roles/sys-ctl-hlth-wazuh-agent/** roles/web-app-wazuh/** group_vars/** plugins/** utils/**
from __future__ import annotations

import json
import unittest

from utils import PROJECT_ROOT
from utils.roles.applications.wazuh.monitoring import read_role

from ._play import (
    APPLICATION,
    CHECKER,
    FIELD,
    HOST,
    MANAGER,
    ROLE,
    SETTINGS,
    RolePlay,
    now,
)

READ, SILENT, UNIT = "web-app-matomo", "web-app-pixelfed", "svc-net-tor"
DECLARED = SETTINGS["svc-wazuh-agent"]
NODE = f"{'a' * 56}.onion"


class ReadingPlay(RolePlay):
    def setUp(self) -> None:
        super().setUp()
        self.groups = {APPLICATION: [MANAGER], READ: [HOST], SILENT: [HOST]}
        for application in (READ, SILENT):
            self.run_container(application)

    def settings(self, folder: object = None) -> dict:
        return json.loads(now((folder or self.relay) / "settings.json"))

    def monitor(self, application: str, entity: str, **contract: object) -> None:
        """
        Args:
            application: a role.
            entity: its first service.
            contract: what the inventory changes in its monitoring.
        """
        self.applications[application] = {
            "services": {entity: {"monitoring": contract}}
        }


class TestEveryApplicationIsProven(ReadingPlay, unittest.TestCase):
    def test_a_marker_of_every_application_is_found_without_a_change(self) -> None:
        self.deploy()
        lines = [json.loads(line) for line in now(self.journal).splitlines()]
        self.assertEqual({READ, SILENT}, {line[FIELD] for line in lines})
        self.assertEqual(1, len(set(self.world()["markers"])))
        self.assertEqual(0, self.changes(self.deploy()))
        self.assertEqual(2, len(set(self.world()["markers"])))

    def test_all_are_asked_before_a_silent_one_fails_the_deploy(self) -> None:
        self.variables = {"RUNTIME": "github"}
        self.set("indexer", blind=[SILENT])
        green, output = self.play()
        self.assertFalse(green, output)
        self.assertIn(f"- {SILENT}: ", output)
        self.assertNotIn(f"- {READ}: ", output)
        self.assertIn("systemctl status wazuh-agent wazuh-relay", output)

    def test_in_production_a_silent_application_is_a_message(self) -> None:
        self.set("indexer", blind=[SILENT])
        output = self.deploy()
        self.assertIn(f"- {SILENT}: ", output)
        sent = [call for call in self.calls() if "alm-compose" in call]
        self.assertEqual(1, len(sent))
        self.assertIn(SILENT.replace("-", "\\x2d"), sent[0])

    def test_only_what_this_deploy_brought_is_expected(self) -> None:
        self.variables = {"RUNTIME": "github", "APPLICATIONS_WHITELIST": [READ]}
        self.set("indexer", blind=[SILENT])
        self.deploy()

    def test_a_swarm_is_searched_for_every_application(self) -> None:
        self.groups = {
            APPLICATION: [HOST],
            READ: [MANAGER],
            SILENT: [MANAGER],
            "svc-swarm-node": [HOST, MANAGER],
            "svc-swarm-manager": [HOST],
        }
        self.variables = {"RUNTIME": "github"}
        self.set("manager", host=HOST, names=[HOST], container="wazuh_manager.1")
        self.set("indexer", container="wazuh_indexer.1")
        world = self.world()
        mine = world["containers"][HOST]
        world["containers"] = {
            HOST: {name: held for name, held in mine.items() if READ in name}
        }
        self.write(world)
        green, output = self.play()
        self.assertFalse(green, output)
        self.assertIn(f"- {SILENT}: it runs nowhere. container ps", output)
        self.assertNotIn(f"- {READ}: ", output)

    def test_a_paused_application_is_not_missed(self) -> None:
        self.variables = {"RUNTIME": "github"}
        self.set("indexer", blind=[SILENT])
        folder = self.compositions / "pixelfed"
        folder.mkdir()
        (folder / ".app-control-state").write_text("stopped\n")
        self.deploy()


class TestTheRelayFollowsTheInventory(ReadingPlay, unittest.TestCase):
    def profiles(self, application: str) -> tuple[str, str]:
        """
        Args:
            application: a role.

        Returns:
            The profile the role declares, and the other one.
        """
        declared = read_role(PROJECT_ROOT / "roles" / application).contract.profile
        return declared, "events" if declared == "full" else "full"

    def test_the_inventory_chooses_the_profile_and_can_take_it_back(self) -> None:
        declared, other = self.profiles(READ)
        self.monitor(READ, "matomo", profile=other)
        self.deploy()
        profiles = self.settings()["profiles"]
        self.assertEqual(other, profiles[READ])
        self.assertEqual("full", profiles[CHECKER])
        self.assertNotIn(APPLICATION, profiles)
        self.assertIn("sqli", self.settings()["attacks"])
        self.applications = {}
        self.variables = {"APPLICATIONS_WHITELIST": [READ]}
        self.deploy()
        self.assertEqual(declared, self.settings()["profiles"][READ])

    def test_a_new_unit_stops_the_socket_before_its_service(self) -> None:
        self.deploy()
        units = ["wazuh-relay.socket", "wazuh-relay.service"]
        world = self.world()
        for name in units:
            world["units"][name] = {"active": True, "enabled": True}
        self.write(world)
        (self.units / units[1]).write_text("[Unit]\n")
        self.calls()
        self.deploy()
        stopped = [call for call in self.calls() if " stop " in call]
        self.assertEqual([f"systemctl stop {name}" for name in units], stopped)

    def test_a_new_profile_counts_while_the_manager_is_paused(self) -> None:
        declared, other = self.profiles(READ)
        self.monitor(READ, "matomo", profile=other)
        self.deploy()
        (self.instance / ".app-control-state").write_text("stopped\n")
        self.applications = {}
        self.deploy()
        self.assertEqual(declared, self.settings()["profiles"][READ])

    def test_an_application_without_a_log_is_neither_read_nor_expected(self) -> None:
        self.monitor(SILENT, "pixelfed", log="none")
        self.set("indexer", blind=[SILENT])
        self.variables = {"RUNTIME": "github"}
        self.deploy()
        self.assertNotIn(SILENT, self.settings()["profiles"])

    def test_a_unit_names_its_application_until_wazuh_leaves(self) -> None:
        self.groups[READ] = []
        self.groups[SILENT] = []
        self.groups[UNIT] = [HOST]
        self.monitor(UNIT, "tor", log="unit:tor.service")
        self.applications[UNIT]["services"]["tor"]["node"] = NODE
        dropin = self.units / "tor.service.d/10-wazuh-agent.conf"
        (self.units / "tor.service").write_text("")
        self.variables = {"RUNTIME": "github"}
        self.deploy()
        self.assertIn(f"LogExtraFields={FIELD}={UNIT}", now(dropin))
        self.deploy(state="absent")
        self.assertFalse(dropin.exists())
        self.assertFalse(self.relay.exists())


class TestTheContainersAreReported(ReadingPlay, unittest.TestCase):
    unit = "wazuh-watch.service"

    def test_every_watched_host_reports_until_wazuh_leaves(self) -> None:
        self.deploy()
        self.assertIn(f"/watch.py {self.watch}/settings.json", self._unit())
        mine = self.settings(self.watch)
        powers = DECLARED["watch"]["powers"]
        self.assertEqual(powers[UNIT], mine["powers"][UNIT])
        self.assertTrue(mine["images"])
        for allowed in mine["images"].values():
            self.assertIn(allowed, powers.values())
        self.assertEqual((ROLE, FIELD), (mine["tag"], mine["field"]))
        held = self.world()["units"][self.unit]
        self.assertTrue(held["active"] and held["enabled"])
        self.assertEqual(0, self.changes(self.deploy()))
        self.watched.mkdir()
        metric = self.work / f"metrics/infinito_deploy.{HOST}.prom"
        metric.parent.mkdir(exist_ok=True)
        metric.touch()
        self.deploy(state="absent")
        for left in (self.units / self.unit, self.watch, self.watched, metric):
            self.assertFalse(left.exists(), left)
        self.assertFalse(self.world()["units"][self.unit]["active"])

    def _unit(self) -> str:
        return now(self.units / self.unit)

    def test_new_rights_reach_the_running_reporter(self) -> None:
        self.deploy()
        self.calls()
        self.deploy(watch={"powers": {READ: ["privileged"]}})
        self.assertEqual(["privileged"], self.settings(self.watch)["powers"][READ])
        self.assertTrue(any(self.unit in call for call in self.calls()))

    def test_the_relay_knows_who_reports_and_which_name_belongs_to_whom(self) -> None:
        self.deploy()
        mine = self.settings()
        self.assertEqual(ROLE, mine["reporter"])
        self.assertIn(READ, mine["hosts"].values())
        self.assertNotIn("", mine["hosts"])
        self.assertEqual(DECLARED["relay"]["views"], mine["views"])


class TestAnotherProgramWatchesOverWazuh(ReadingPlay, unittest.TestCase):
    def test_a_watched_host_is_expected_until_its_agent_leaves(self) -> None:
        self.deploy()
        mine = self.settings(self.checker)
        self.assertEqual(HOST, mine["host"])
        self.assertFalse(mine["leads"])
        self.assertEqual(
            ["wazuh-agent.service", "wazuh-relay.socket", "wazuh-watch.service"],
            mine["units"],
        )
        self.assertEqual([HOST], self._expected())
        manager = json.loads(now(self.checker / "manager.json"))
        self.assertIn("wazuh-manager-control status", manager["processes"])
        self.assertIn("/wazuh-events-v5-*/_search", manager["search"])
        self.assertEqual(2, len(list(self.units.glob("*hlth-wazuh-agent*"))))
        self.deploy(state="absent")
        self.assertEqual([], self._expected())
        self.assertEqual([], list(self.units.glob("*hlth-wazuh-agent*")))

    def _expected(self) -> list[str]:
        return sorted(path.name for path in (self.checker / "hosts").iterdir())

    def test_a_host_that_left_the_inventory_is_not_expected(self) -> None:
        self.deploy()
        (self.checker / "hosts/node-gone").write_text("")
        self.deploy()
        self.assertEqual([HOST], self._expected())

    def test_the_host_of_the_manager_checks_even_without_an_agent(self) -> None:
        self.family, self.distribution = "Archlinux", "Archlinux"
        self.groups = {APPLICATION: [HOST]}
        self.set("manager", host=HOST)
        self.deploy()
        mine = self.settings(self.checker)
        self.assertTrue(mine["leads"])
        self.assertEqual([], mine["units"])
        self.assertEqual([], self._expected())


if __name__ == "__main__":
    unittest.main()
