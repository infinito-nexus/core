# covers: roles/sys-svc-wazuh-agent/** roles/web-app-wazuh/** roles/svc-net-firewall/** group_vars/** plugins/** utils/** tests/utils/**
from __future__ import annotations

import shutil
import stat
import unittest

from tests.utils.nftables import passes
from utils.packages.source_files import source_files
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT
from ._play import (
    ADDRESSES,
    AGENT_PORT,
    CHECK,
    CONTAINER,
    HOST,
    JOIN,
    MANAGER,
    ROLE,
    RolePlay,
    now,
)

RESTART = ["systemctl stop", "systemctl start"]


class TestTheRoleWatchesItsHost(RolePlay, unittest.TestCase):
    def _restarts(self) -> list[str]:
        return [call for call in self.calls() if call in RESTART]

    def test_the_first_deploy_enrols_and_the_second_changes_nothing(self) -> None:
        first = self.deploy()
        self.assertEqual(["001"], self.listed(HOST))
        self.assertTrue(self.world()["unit"]["active"])
        self.assertTrue(self.world()["unit"]["enabled"])
        (timer,) = self.units.glob("*.timer")
        self.assertEqual(
            {"active": True, "enabled": True}, self.world()["units"][timer.name]
        )
        self.assertNotIn(self.world()["manager"]["spent"][0], first)
        self.assertEqual(0, self.changes(self.deploy()))
        self.assertEqual(["001"], self.listed(HOST))

    def test_a_new_revision_replaces_the_key_in_one_deploy(self) -> None:
        self.deploy()
        replaced = self.key()
        self.deploy(key_revision=2)
        self.assertNotEqual(replaced, self.key())
        self.assertEqual(["002"], self.listed(HOST))
        self.assertEqual(["900"], self.listed(MANAGER))
        self.assertEqual(0, self.changes(self.deploy(key_revision=2)))

    def test_a_host_stays_watched_when_its_new_key_gets_no_token(self) -> None:
        self.deploy()
        names = self.world()["manager"]["names"]
        self.set("manager", names=[])
        green, output = self.play(key_revision=2)
        self.assertFalse(green, output)
        self.assertEqual(["001"], self.listed(HOST))
        self.assertTrue(self.world()["unit"]["active"])
        self.set("manager", names=names)
        self.deploy(key_revision=2)
        self.assertEqual(["002"], self.listed(HOST))

    def test_a_new_or_renewed_authority_enrols_the_host_again(self) -> None:
        self.deploy()
        self.authority()
        self.deploy()
        self.assertEqual(["002"], self.listed(HOST))
        self.authority_key()
        self.authority()
        self.deploy()
        self.assertEqual(["003"], self.listed(HOST))

    def test_settings_somebody_changed_are_restored_with_a_restart(self) -> None:
        self.deploy()
        config = self.home / "etc/ossec.conf"
        written = now(config)
        config.write_text("<ossec_config/>\n")
        self.calls()
        self.deploy()
        self.assertEqual(written, now(config))
        self.assertEqual(RESTART, self._restarts())

    def test_a_new_version_restarts_the_agent(self) -> None:
        self.deploy()
        self.calls()
        self.version = "5.0.1"
        self.deploy()
        self.assertEqual(RESTART, self._restarts())
        self.assertEqual(["001"], self.listed(HOST))

    def test_new_settings_restart_the_agent_after_a_deploy_that_broke_off(
        self,
    ) -> None:
        roles = self.work / "roles"
        (roles / ROLE).unlink()
        shutil.copytree(PROJECT_ROOT / "roles" / ROLE, roles / ROLE)
        self.deploy()
        options = roles / ROLE / "templates/local_internal_options.conf.j2"
        with options.open("a") as template:
            template.write("agent.debug=1\n")
        self.set("unit", broken=True)
        green, output = self.play()
        self.assertFalse(green, output)
        self.set("unit", broken=False)
        self.calls()
        self.deploy()
        self.assertEqual(RESTART, self._restarts())

    def test_an_agent_that_never_connected_starts_anew_in_the_next_deploy(
        self,
    ) -> None:
        self.set("unit", mute=True)
        self.assert_red_by_name()
        self.set("unit", mute=False)
        self.calls()
        self.deploy()
        self.assertEqual(RESTART, self._restarts())
        self.assertEqual(0, self.changes(self.deploy()))

    def test_a_program_that_holds_the_packages_is_waited_for(self) -> None:
        for state in ("present", "absent"):
            with self.subTest(state=state):
                self.set("lock", seconds=300)
                self.deploy(state=state)
                self.assertIn(f"package {state} wazuh-agent", self.calls())

    def test_a_manager_that_answers_late_still_forgets_the_host(self) -> None:
        self.deploy()
        self.set("manager", silent=2)
        self.deploy(state="absent")
        self.assertEqual([], self.listed(HOST))

    def test_a_second_agent_of_its_name_is_cleared_away(self) -> None:
        self.deploy()
        agents = self.world()["manager"]["agents"]
        double = {"id": "800", "name": HOST, "status": "disconnected"}
        self.set("manager", agents=[*agents, double])
        self.deploy()
        self.assertEqual(["002"], self.listed(HOST))

    def test_the_agent_talks_to_no_manager_with_the_certificate_of_another(
        self,
    ) -> None:
        for fault in ("other authority", "other name"):
            with self.subTest(fault=fault):
                self.hold()
                self.set("manager", certificate_faults=[fault])
                self.assertIn("status='pending'", self.assert_red_by_name())
                (agent,) = self.world()["manager"]["agents"][1:]
                self.assertEqual("never_connected", agent["status"])

    def test_the_manager_runs_no_command_on_the_host(self) -> None:
        self.set("manager", orders=["restart the agent"])
        self.deploy()
        self.assertEqual([], self.world()["unit"]["obeyed"])

    def test_the_agent_cannot_store_an_upgrade_file(self) -> None:
        self.deploy()
        mode = (self.home / "var/incoming").stat().st_mode
        self.assertEqual(0, mode & (stat.S_IWGRP | stat.S_IWOTH))


class TestTheRoleSaysWhatItLacks(RolePlay, unittest.TestCase):
    def test_a_state_it_does_not_know_stops_the_host_by_name(self) -> None:
        for step in (JOIN, CHECK):
            for state in ("disabled", False):
                with self.subTest(step=step, state=state):
                    self.steps = (step,)
                    green, output = self.play(state=state)
                    self.assertFalse(green, output)
                    self.assertIn(
                        f"{HOST} asks for the state '{state}' of its Wazuh agent",
                        output,
                    )
                    self.assertEqual([], self.calls())

    def test_a_host_the_manager_does_not_hear_fails_by_name(self) -> None:
        self.set("manager", deaf=True)
        self.assertIn("never_connected", self.assert_red_by_name())

    def test_a_host_without_an_agent_fails_the_check_alone(self) -> None:
        self.steps = (CHECK,)
        self.assert_red_by_name()
        self.steps = RolePlay.steps
        self.deploy()
        self.steps = (CHECK,)
        self.deploy()

    def test_a_host_whose_manager_is_gone_is_named_too(self) -> None:
        self.set("manager", container="another-container")
        self.steps = (CHECK,)
        green, output = self.play()
        self.assertFalse(green, output)
        self.assertIn(
            f"The Wazuh manager of {HOST} ended 'active' with: "
            f"no container {CONTAINER} runs on {MANAGER}",
            output,
        )

    def test_a_manager_that_mints_no_token_says_why(self) -> None:
        self.set("manager", names=[])
        self.assertIn("is not in the certificate", self.assert_red_by_name())

    def test_a_refused_enrolment_says_where_and_why_and_hides_the_token(self) -> None:
        self.set("manager", forgetful=True)
        output = self.assert_red_by_name()
        self.assertIn(f"its enrolment at {MANAGER}:{AGENT_PORT}", output)
        self.assertIn("the manager rejected the token", output)
        self.assertNotIn("eyJ", output)

    def test_a_state_from_before_the_restart_proves_nothing(self) -> None:
        self.deploy()
        self.set("unit", mute=True)
        self.steps = (JOIN,)
        self.assert_red_by_name(key_revision=2)


class TestTheRoleFindsItsManager(RolePlay, unittest.TestCase):
    def _endpoint(self) -> str:
        config = now(self.home / "etc/ossec.conf")
        return config.split("<endpoint>")[1].split("</endpoint>")[0]

    def test_a_swarm_is_dialled_at_its_first_manager(self) -> None:
        self.groups = {
            "web-app-wazuh": [HOST, MANAGER],
            "svc-swarm-node": [HOST, MANAGER],
            "svc-swarm-manager": [MANAGER],
        }
        self.set("manager", container="wazuh_manager.1")
        self.deploy()
        self.assertEqual(f"{MANAGER}:{AGENT_PORT}/wazuh-manager/", self._endpoint())

    def test_a_host_with_a_manager_of_its_own_dials_itself(self) -> None:
        self.groups = {"web-app-wazuh": [MANAGER, HOST]}
        self.set("manager", host=HOST, names=[HOST])
        self.deploy()
        self.assertEqual(f"{HOST}:{AGENT_PORT}/wazuh-manager/", self._endpoint())

    def test_a_debug_deploy_runs_the_daily_check_after_the_agent_joined(self) -> None:
        self.groups = {"web-app-wazuh": [MANAGER, HOST]}
        self.set("manager", host=HOST, names=[HOST])
        daily = "web-app-wazuh.1.infinito.test.service"
        (self.units / daily).touch()
        self.variables = {
            "DEBUG": True,
            "SYS_SERVICE_VERSION_SUFFIX": ".1.infinito.test",
        }
        self.deploy()
        calls = self.calls()
        self.assertLess(
            calls.index("systemctl start"), calls.index(f"systemctl start {daily}")
        )

    def test_a_peer_of_the_mesh_is_dialled_at_its_mesh_address(self) -> None:
        self.applications = {
            "svc-net-wireguard": {
                "networks": {
                    "interfaces": [
                        {
                            "name": "mesh",
                            "host": HOST,
                            "address": "2001:db8::9",
                            "primary": True,
                            "peers": [{"host": MANAGER, "address": "2001:db8::8"}],
                        }
                    ]
                }
            }
        }
        self.set("manager", names=["2001:db8::8"])
        self.set("firewall", agents_ipv6=["::1", "2001:db8::9"])
        self.deploy()
        self.assertEqual(f"[2001:db8::8]:{AGENT_PORT}/wazuh-manager/", self._endpoint())

    def test_a_new_host_is_admitted_before_it_connects(self) -> None:
        self.set("firewall", port=0, agents_ipv4=["127.0.0.1", ADDRESSES[MANAGER]])
        self.deploy()
        self.assertEqual(1, self.calls().count("nft -f"))
        self.assertIn(ADDRESSES[HOST], self.world()["firewall"]["agents_ipv4"])
        self.assertEqual(AGENT_PORT, self.world()["firewall"]["port"])
        self.assertEqual(["web-app-wazuh.conf"], self.world()["files_of_root"])
        self.assertEqual(0, self.changes(self.deploy()))

    def test_the_agent_port_answers_the_hosts_of_the_inventory_and_nobody_else(
        self,
    ) -> None:
        self.set("firewall", agents_ipv4=["127.0.0.1", ADDRESSES[MANAGER]])
        self.deploy()
        ruleset = self.world()["firewall"]["ruleset"]
        for address in ADDRESSES.values():
            with self.subTest(host=address):
                self.assertTrue(passes(ruleset, address, AGENT_PORT))
        for address in ("192.0.2.77", "2001:db8::77"):
            with self.subTest(stranger=address):
                self.assertFalse(passes(ruleset, address, AGENT_PORT))
                self.assertTrue(passes(ruleset, address, AGENT_PORT + 1))
                self.assertTrue(passes(ruleset, address, AGENT_PORT, interface="lo"))

    def test_the_agent_port_is_the_one_the_host_of_the_manager_sets(self) -> None:
        self.ports[HOST] = AGENT_PORT + 1
        self.set("firewall", agents_ipv4=["127.0.0.1", ADDRESSES[MANAGER]])
        self.deploy()
        self.assertEqual(f"{MANAGER}:{AGENT_PORT}/wazuh-manager/", self._endpoint())
        self.assertEqual(AGENT_PORT, self.world()["firewall"]["port"])

    def test_a_host_the_manager_finds_no_address_for_is_named_before_it_joins(
        self,
    ) -> None:
        unknown = f"{HOST}..invalid"
        self.addresses[HOST] = unknown
        output = self.assert_red_by_name()
        self.assertIn(f"resolves no address for {unknown}", output)
        self.assertNotIn("nft -f", self.calls())
        self.assertEqual([], self.listed(HOST))

    def test_what_the_test_of_another_application_left_misleads_nobody(self) -> None:
        left = str(PROJECT_ROOT / "roles/web-app-matomo" / ROLE_FILE_VARS_MAIN)
        self.steps = ({"ansible.builtin.include_vars": {"file": left}}, JOIN, CHECK)
        self.deploy()
        self.assertEqual(["001"], self.listed(HOST))


class TestTheRoleLeavesAHostAlone(RolePlay, unittest.TestCase):
    def test_a_host_without_a_package_is_named(self) -> None:
        self.family, self.distribution = "Archlinux", "Archlinux"
        output = self.deploy()
        self.assertIn(f"Wazuh does not watch {HOST}", output)
        self.assertEqual([], self.listed(HOST))
        self.assertEqual([], self.calls())
        self.assertEqual(0, self.changes(output))

    def test_a_paused_manager_is_named_and_not_asked(self) -> None:
        marker = self.instance / ".app-control-state"
        marker.write_text("stopped\n")
        output = self.deploy()
        self.assertIn(f"Wazuh does not watch {HOST}", output)
        self.assertEqual([], self.calls())
        marker.write_text("started\n")
        self.deploy()
        self.assertEqual(["001"], self.listed(HOST))

    def test_an_inventory_without_wazuh_asks_nobody(self) -> None:
        self.groups = {}
        self.assertEqual(0, self.changes(self.deploy()))
        self.assertEqual([], self.calls())

    def test_a_preview_changes_neither_the_host_nor_the_manager(self) -> None:
        self.deploy()
        self.assertEqual(0, self.changes(self.deploy("--check")))
        self.calls()
        held, config = self.world(), now(self.home / "etc/ossec.conf")
        self.assertLess(0, self.changes(self.deploy("--check", key_revision=2)))
        self.assertEqual({"container exec python3"}, set(self.calls()))
        self.assertEqual(held, self.world())
        self.assertEqual(config, now(self.home / "etc/ossec.conf"))

    def test_a_preview_ends_green_on_a_new_host_and_on_new_settings(self) -> None:
        self.assertLess(0, self.changes(self.deploy("--check")))
        self.assertFalse(self.home.exists())
        self.deploy()
        (self.home / "etc/ossec.conf").write_text("<ossec_config/>\n")
        self.assertLess(0, self.changes(self.deploy("--check")))

    def test_the_removal_takes_the_files_of_the_package_source(self) -> None:
        self.replaced = {}
        for family in ("Debian", "RedHat"):
            with self.subTest(family=family):
                self.family, self.distribution = family, family
                output = self.deploy("--check", state="absent")
                facts = {"os_family": family, "distribution": family}
                files = source_files("wazuh-agent", facts, PROJECT_ROOT)
                self.assertEqual(2, len(files))
                for file in files:
                    self.assertIn(f"(item={file})", output)

    def test_switched_off_the_agent_leaves_the_host_and_the_manager(self) -> None:
        for family, purges in {"Debian": 1, "RedHat": 0}.items():
            with self.subTest(family=family):
                self.family, self.distribution = family, family
                self.hold()
                self.purges.write_text("")
                self.deploy()
                self.sources.write_text("Types: deb\n")
                self.calls()
                self.deploy(state="absent")
                self.assertFalse(self.home.exists())
                self.assertFalse(self.sources.exists())
                self.assertFalse(self.world()["unit"]["active"])
                self.assertEqual([], self.listed(HOST))
                self.assertEqual(["900"], self.listed(MANAGER))
                self.assertIn("package absent wazuh-agent", self.calls())
                self.assertEqual(purges, len(now(self.purges).splitlines()))


class TestTheCheckFromOutside(RolePlay, unittest.TestCase):
    def test_a_deploy_without_wazuh_brings_the_check_of_a_new_version_back(
        self,
    ) -> None:
        self.deploy()
        (timer,) = self.units.glob("*.timer")
        timer.unlink()
        self.write({**self.world(), "units": {}})
        self.steps = (CHECK,)
        self.deploy()
        self.assertTrue(timer.exists())
        self.assertEqual(
            {"active": True, "enabled": True}, self.world()["units"][timer.name]
        )

    def test_a_deploy_without_wazuh_asks_no_manager_for_a_host_without_an_agent(
        self,
    ) -> None:
        self.steps = (CHECK,)
        self.variables = {"WAZUH_AGENT_DEPLOYED": ["web-app-matomo"]}
        self.addresses[MANAGER] = f"{MANAGER}..invalid"
        self.deploy(state="absent")
        self.assertFalse(self.checker.exists())
        self.checker.mkdir(parents=True)
        self.family, self.distribution = "Archlinux", "Archlinux"
        self.deploy()
        self.assertTrue(self.checker.exists())

    def test_a_host_without_an_agent_loses_the_check_with_its_manager(self) -> None:
        self.family, self.distribution = "Archlinux", "Archlinux"
        self.groups = {"web-app-wazuh": [MANAGER, HOST]}
        self.set("manager", host=HOST, names=[HOST])
        self.deploy()
        self.assertTrue(self.checker.exists())
        self.groups = {"web-app-wazuh": [MANAGER]}
        self.set("manager", host=MANAGER, names=[MANAGER])
        self.deploy()
        self.assertFalse(self.checker.exists())
        self.assertEqual([], [*self.units.glob("*.timer")])


if __name__ == "__main__":
    unittest.main()
