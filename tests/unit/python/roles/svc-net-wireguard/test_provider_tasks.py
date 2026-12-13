from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN, ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

ROLE = f"{PROJECT_ROOT}/roles/svc-net-wireguard"
MAIN = f"{ROLE}/{ROLE_FILE_TASKS_MAIN}"
CORE = f"{ROLE}/tasks/00_core.yml"
PROVIDER = f"{ROLE}/tasks/02_provider.yml"
ABSENT = f"{ROLE}/tasks/03_provider_absent.yml"
KILLSWITCH = f"{ROLE}/templates/nftables.conf.j2"
FIREWALL_VARS = f"{PROJECT_ROOT}/roles/svc-net-firewall/{ROLE_FILE_VARS_MAIN}"
FIREWALL_INCLUDE = "svc-net-firewall"
CONTRACT = f"{PROJECT_ROOT}/group_vars/all/21_wireguard.yml"
UNIT_MODULE = "ansible.builtin.systemd_service"
KEY = "A" * 43 + "="

filter_loader.add_directory(f"{ROLE}/filter_plugins")
filter_loader.add_directory(f"{PROJECT_ROOT}/plugins/filter/get")


def _tasks(path: str) -> list[dict]:
    return load_yaml_any(path)


def _task(path: str, name: str) -> dict:
    return next(task for task in _tasks(path) if task.get("name") == name)


def _role_vars(**overrides: Any) -> dict:
    declared = DataLoader().load_from_file(
        f"{ROLE}/{ROLE_FILE_VARS_MAIN}", trusted_as_template=True
    )
    floor = load_yaml_any(CONTRACT)["CONTAINER_SCOPE_MIN_VERSIONS"]
    return {
        **declared,
        "CONTAINER_SCOPE_MIN_VERSIONS": floor,
        "application_id": "svc-net-wireguard",
        **overrides,
    }


def _evaluate(expression: Any, variables: dict, conditional: bool = False) -> Any:
    templar = Templar(loader=DataLoader(), variables=variables)
    trusted = _trust_as_template(expression)
    if conditional:
        return templar.evaluate_conditional(trusted)
    return templar.template(trusted)


def _conditions(task: dict) -> list[str]:
    when = task.get("when", [])
    return [when] if isinstance(when, str) else list(when)


def _runs(task: dict, variables: dict) -> bool:
    return all(_evaluate(condition, variables, True) for condition in _conditions(task))


def _holds(task: dict, variables: dict) -> bool:
    return all(
        _evaluate(condition, variables, True)
        for condition in task["ansible.builtin.assert"]["that"]
    )


def _profile(**overrides: Any) -> dict:
    profile = {
        "enabled": True,
        "public_key": KEY,
        "endpoint": {"host": "vpn.example.org", "port": 1637},
        "scope": {
            "roles": [],
            "bridges": [{"name": "agentbr0", "subnet": "192.168.243.0/24"}],
        },
    }
    profile.update(overrides)
    return profile


def _module(task: dict) -> str:
    return next(
        key
        for key in task
        if key.startswith("ansible.builtin.") or key == "include_tasks"
    )


def _started_unit(variables: dict) -> str:
    task = next(task for task in _tasks(PROVIDER) if UNIT_MODULE in task)
    return _evaluate(task[UNIT_MODULE]["name"], variables)


def _unit_instance(unit: str) -> str:
    return unit.partition("@")[2].rpartition(".")[0]


def _created_table() -> list[str]:
    firewall = load_yaml_any(FIREWALL_VARS)
    variables = _role_vars(
        WIREGUARD_PROVIDER_PLAN={"scope_v4": [], "mesh_names": []},
        ansible_parent_role_names=[Path(ROLE).name],
    )
    variables.update(
        {key: _trust_as_template(value) for key, value in firewall.items()}
    )
    rendered = _evaluate(read_text(str(KILLSWITCH)), variables)
    return list(re.search(r"^table (\S+) (\S+)$", rendered, re.MULTILINE).groups())


SWARM = "🛂 Refuse the provider tunnel in swarm mode"
TOR = "🛂 Refuse a provider scope beside Tor route all"
STALE = "🛑 Refuse a scoped role whose network carries another bridge name"


class TestHostRefusals(unittest.TestCase):
    def test_swarm_mode_is_refused(self) -> None:
        task = _task(PROVIDER, SWARM)
        for swarm, holds in ((False, True), (True, False)):
            with self.subTest(swarm=swarm):
                self.assertEqual(holds, _holds(task, {"IS_SWARM_MODE": swarm}))

    def test_tor_route_all_with_a_scope_is_refused(self) -> None:
        task = _task(PROVIDER, TOR)
        cases = (
            (True, ["svc-net-tor"], "all", False),
            (True, ["svc-net-tor"], "onion", True),
            (True, [], "all", True),
            (False, ["svc-net-tor"], "all", True),
        )
        for scoped, groups, route, holds in cases:
            variables = {
                "WIREGUARD_PROVIDER_SCOPED": scoped,
                "group_names": groups,
                "WIREGUARD_TOR_ROUTE": route,
                "inventory_hostname": "pi",
            }
            with self.subTest(scoped=scoped, groups=groups, route=route):
                self.assertEqual(holds, _holds(task, variables))

    def test_ipv6_networking_is_not_refused(self) -> None:
        variables = {
            "WIREGUARD_PROVIDER_VIOLATIONS": [],
            "IS_SWARM_MODE": False,
            "WIREGUARD_PROVIDER_SCOPED": True,
            "WIREGUARD_PROVIDER": _profile(),
            "group_names": ["svc-net-wireguard"],
            "NETWORK_IPV6_ENABLED": True,
        }
        asserts = [
            task for task in _tasks(PROVIDER) if "ansible.builtin.assert" in task
        ]
        self.assertTrue(asserts)
        for task in asserts:
            with self.subTest(task=task["name"]):
                self.assertTrue(_holds(task, variables))

    def test_a_violation_is_refused(self) -> None:
        task = _task(PROVIDER, "🛂 Refuse a provider profile that cannot be deployed")
        self.assertTrue(_holds(task, {"WIREGUARD_PROVIDER_VIOLATIONS": []}))
        self.assertFalse(
            _holds(task, {"WIREGUARD_PROVIDER_VIOLATIONS": ["x is wrong"]})
        )


class TestSkipAndFailure(unittest.TestCase):
    def _host(self, mode: str, meshes: list[str], enabled: bool) -> tuple[bool, bool]:
        variables = _role_vars(
            IS_COMPOSE_MODE=mode == "compose",
            WIREGUARD_MESH_NAMES=meshes,
            WIREGUARD_PROVIDER=_profile(enabled=enabled),
        )
        include = next(
            task for task in _tasks(MAIN) if task.get("include_tasks") == "00_core.yml"
        )
        runs = _runs(include, variables)
        fails = _runs(
            _task(CORE, "🛑 Fail when the inventory carries no mesh for this host"),
            variables,
        )
        return runs, fails

    def test_a_provider_only_host_is_not_skipped(self) -> None:
        for mode in ("compose", "swarm"):
            with self.subTest(mode=mode):
                self.assertEqual((True, False), self._host(mode, [], True))

    def test_a_host_without_mesh_or_provider_keeps_its_behaviour(self) -> None:
        self.assertFalse(self._host("compose", [], False)[0])
        self.assertEqual((True, True), self._host("swarm", [], False))
        self.assertEqual((True, False), self._host("compose", ["wg0"], False))


def order_findings(tasks: list[dict]) -> list[str]:
    found = []
    asserts = [
        index for index, task in enumerate(tasks) if "ansible.builtin.assert" in task
    ]
    changes = [
        index
        for index, task in enumerate(tasks)
        if {"ansible.builtin.template", UNIT_MODULE, "ansible.builtin.include_role"}
        & set(task)
    ]
    if not asserts or not changes or max(asserts) > min(changes):
        found.append("a change precedes the validation")
    firewall = [
        index
        for index, task in enumerate(tasks)
        if task.get("ansible.builtin.include_role", {}).get("name") == FIREWALL_INCLUDE
    ]
    units = [index for index, task in enumerate(tasks) if UNIT_MODULE in task]
    if not firewall or not units or firewall[0] > units[0]:
        found.append("the tunnel starts before the killswitch is loaded")
    return found


class TestTaskOrder(unittest.TestCase):
    def test_the_killswitch_loads_before_the_tunnel_starts(self) -> None:
        tasks = _tasks(PROVIDER)
        self.assertEqual([], order_findings(tasks))
        firewall = next(
            index
            for index, task in enumerate(tasks)
            if task.get("ansible.builtin.include_role", {}).get("name")
            == FIREWALL_INCLUDE
        )
        unit = next(index for index, task in enumerate(tasks) if UNIT_MODULE in task)
        swapped = list(tasks)
        swapped[firewall], swapped[unit] = swapped[unit], swapped[firewall]
        self.assertTrue(order_findings(swapped))

    def test_the_tunnel_unit_is_enabled_for_boot(self) -> None:
        task = next(task for task in _tasks(PROVIDER) if UNIT_MODULE in task)[
            UNIT_MODULE
        ]
        self.assertIs(True, task["enabled"])
        variables = _role_vars()
        rendered = next(
            step for step in _tasks(PROVIDER) if "ansible.builtin.template" in step
        )
        config = _evaluate(rendered["ansible.builtin.template"]["dest"], variables)
        self.assertEqual(Path(config).stem, _unit_instance(_started_unit(variables)))
        for changed, state in ((True, "restarted"), (False, "started")):
            with self.subTest(changed=changed):
                rendered = {"wireguard_provider_rendered": {"changed": changed}}
                self.assertEqual(state, _evaluate(task["state"], rendered))

    def test_the_provider_gate_reuses_the_handshake_filter(self) -> None:
        wait = _task(PROVIDER, "⏳ Wait until the provider peer has a fresh handshake")
        fail = _task(PROVIDER, "🛑 Fail hard when the provider peer never handshaked")
        fresh = f"1000\n{KEY}\t990\n"
        cases = {
            "fresh": (fresh, True),
            "stale": (f"1000\n{KEY}\t10\n", False),
            "none": ("1000\n", False),
        }
        for label, (stdout, handshaken) in cases.items():
            variables = {
                "WIREGUARD_PROVIDER": _profile(),
                "wireguard_provider_handshake": {"rc": 0, "stdout": stdout},
            }
            with self.subTest(label):
                self.assertEqual(
                    handshaken,
                    all(
                        _evaluate(condition, variables, True)
                        for condition in wait["until"]
                    ),
                )
                self.assertEqual(not handshaken, _runs(fail, variables))


class TestForwarding(unittest.TestCase):
    def test_forwarding_follows_hub_and_scope(self) -> None:
        task = _task(CORE, "🔀 Enable forwarding on the hub and for the provider scope")
        for hub, scoped in ((True, False), (False, True), (False, False), (True, True)):
            variables = _role_vars(
                WIREGUARD_IS_HUB=hub, WIREGUARD_PROVIDER_SCOPED=scoped
            )
            parameters = _evaluate("{{ WIREGUARD_SYSCTL_PARAMETERS }}", variables)
            with self.subTest(hub=hub, scoped=scoped):
                if hub or scoped:
                    self.assertEqual({"net.ipv4.ip_forward": "1"}, parameters)
                else:
                    self.assertEqual({}, parameters)
                self.assertEqual(hub or scoped, _runs(task, variables))

    def test_only_a_valid_enabled_scope_counts_as_scoped(self) -> None:
        cases = (
            (_profile(), [], True),
            (_profile(), ["networks.provider.dns is empty"], False),
            (_profile(enabled=False), [], False),
            (_profile(scope={"roles": [], "bridges": []}), [], False),
        )
        for profile, violations, scoped in cases:
            variables = _role_vars(
                WIREGUARD_PROVIDER=profile, WIREGUARD_PROVIDER_VIOLATIONS=violations
            )
            with self.subTest(profile=profile["scope"], violations=violations):
                self.assertEqual(
                    scoped, _evaluate("{{ WIREGUARD_PROVIDER_SCOPED }}", variables)
                )


class TestStaleScopeNetwork(unittest.TestCase):
    def test_a_stale_scope_network_is_refused(self) -> None:
        task = _task(PROVIDER, STALE)
        planned = {"bridges": {"web-app-agent": "wgs0123456789ab"}}
        option = "com.docker.network.bridge.name"
        cases = {
            "missing network": ({"rc": 1, "stdout": ""}, False),
            "matching name": (
                {
                    "rc": 0,
                    "stdout": f'[{{"Options": {{"{option}": "wgs0123456789ab"}}}}]',
                },
                False,
            ),
            "another name": (
                {"rc": 0, "stdout": f'[{{"Options": {{"{option}": "br-1234"}}}}]'},
                True,
            ),
            "no name": ({"rc": 0, "stdout": '[{"Options": {}}]'}, True),
        }
        for label, (result, refused) in cases.items():
            variables = {
                "item": {**result, "scoped_role": "web-app-agent"},
                "WIREGUARD_PROVIDER_PLAN": planned,
            }
            with self.subTest(label):
                self.assertEqual(refused, _runs(task, variables))


def _leftovers(*exists: bool) -> dict:
    return {
        "wireguard_provider_files": {
            "results": [{"stat": {"exists": found}} for found in exists]
        }
    }


ENGINE = "🛂 Refuse a role scope on an engine without gateway priorities"
GATEWAY = "🧭 Check that every running scoped container routes out through its scope"
SCOPED_ROLE = "web-app-agent"


def _engine(version: str) -> dict:
    return {"stdout": json.dumps({"Client": {}, "Server": {"Version": version}})}


def _scope_network(*containers: str) -> dict:
    inspected = [{"Containers": {container: {} for container in containers}}]
    return {
        "results": [
            {"rc": 0, "stdout": json.dumps(inspected), "scoped_role": SCOPED_ROLE}
        ]
    }


def _container(own: str, **others: dict) -> dict:
    return {
        "Name": "/agent-app",
        "NetworkSettings": {
            "Networks": {
                own: {"Gateway": "192.168.101.1", "GwPriority": 100},
                **others,
            }
        },
    }


class TestRoleScopeGateway(unittest.TestCase):
    def setUp(self) -> None:
        self.own = _evaluate(f"{{{{ '{SCOPED_ROLE}' | entity_name }}}}", {})
        self.profile = _profile(scope={"roles": [SCOPED_ROLE], "bridges": []})

    def test_a_role_scope_needs_an_engine_with_gateway_priorities(self) -> None:
        task = _task(PROVIDER, ENGINE)
        variables = _role_vars(WIREGUARD_PROVIDER=self.profile)
        for version, holds in (("28.0.0", True), ("29.1.2", True), ("27.5.1", False)):
            with self.subTest(version=version):
                variables["wireguard_docker_version"] = _engine(version)
                self.assertEqual(holds, _holds(task, variables))
        bridges_only = _role_vars(WIREGUARD_PROVIDER=_profile())
        self.assertTrue(_holds(task, bridges_only))

    def _refused(self, *containers: dict) -> bool:
        block = _task(PROVIDER, GATEWAY)
        fail = next(task for task in block["block"] if "ansible.builtin.fail" in task)
        variables = {
            "WIREGUARD_PROVIDER": self.profile,
            "wireguard_scope_networks": _scope_network(
                *[f"c{index}" for index in range(len(containers))]
            ),
            "wireguard_scope_inspected": {"stdout": json.dumps(list(containers))},
        }
        variables.update(
            {key: _trust_as_template(value) for key, value in block["vars"].items()}
        )
        return _runs(block, variables) and _runs(fail, variables)

    def test_a_dual_homed_container_pinned_to_its_scope_passes(self) -> None:
        shared = {"Gateway": "192.168.200.1", "GwPriority": 0}
        internal = {"Gateway": "", "GwPriority": 0}
        self.assertFalse(self._refused(_container(self.own, postgres=shared)))
        self.assertFalse(self._refused(_container(self.own, backend=internal)))
        self.assertFalse(self._refused(_container(self.own)))
        self.assertFalse(self._refused())

    def test_a_dual_homed_container_that_may_route_beside_its_scope_fails(self) -> None:
        for label, shared in {
            "equal priority": {"Gateway": "192.168.200.1", "GwPriority": 100},
            "higher priority": {"Gateway": "192.168.200.1", "GwPriority": 500},
            "engine without priorities": {"Gateway": "192.168.200.1"},
        }.items():
            with self.subTest(label):
                self.assertTrue(self._refused(_container(self.own, postgres=shared)))


PROJECT = "🧭 Check that every container of a scoped role stays inside its scope"
PROVIDER_DNS = ["10.128.0.1"]
CA_FILE = "/etc/x/ca/root-ca.crt"
RUNNING = "tasks/utils/scope/running.yml"


class TestScopedProjects(unittest.TestCase):
    def test_every_scoped_project_is_checked_against_the_provider(self) -> None:
        include = _task(PROVIDER, PROJECT)
        self.assertIn(RUNNING, include["ansible.builtin.include_tasks"])
        roles = [SCOPED_ROLE, "web-app-other"]
        bridges = {SCOPED_ROLE: "wgs0000000000aa", "web-app-other": "wgs0000000000bb"}
        subnets = {SCOPED_ROLE: "192.168.240.0/24", "web-app-other": "192.168.241.0/24"}
        variables = _role_vars(
            WIREGUARD_PROVIDER=_profile(
                scope={"roles": roles, "bridges": []}, dns=PROVIDER_DNS
            ),
            WIREGUARD_PROVIDER_PLAN={"bridges": bridges},
            WIREGUARD_PROVIDER_ROLE_SUBNETS=subnets,
            DIR_COMPOSITIONS="/opt/compose/",
            CA_TRUST_HOST_FILES=[CA_FILE],
        )
        handed = {
            key: _evaluate(value, variables) for key, value in include["vars"].items()
        }
        names = [_evaluate(f"{{{{ '{role}' | entity_name }}}}", {}) for role in roles]
        self.assertEqual(
            {
                "egress_scope_projects": names,
                "egress_scope_own": {
                    name: {
                        "bridge": bridges[role],
                        "subnet": subnets[role],
                        "writable": [
                            f"/opt/compose/{name}/config/",
                            f"/opt/compose/{name}/volumes/",
                        ],
                        "readable": [f"/opt/compose/{name}/", CA_FILE],
                    }
                    for name, role in zip(names, roles, strict=True)
                },
                "egress_scope_dns": PROVIDER_DNS,
            },
            handed,
        )


class TestTeardown(unittest.TestCase):
    def test_the_absent_path_runs_on_every_disabled_host_meshless_or_not(self) -> None:
        include = next(
            task
            for task in _tasks(MAIN)
            if task.get("ansible.builtin.include_tasks") == "03_provider_absent.yml"
        )
        for mode, meshes in (("compose", []), ("compose", ["wg0"]), ("swarm", [])):
            for enabled in (True, False):
                variables = _role_vars(
                    IS_COMPOSE_MODE=mode == "compose",
                    WIREGUARD_MESH_NAMES=meshes,
                    WIREGUARD_PROVIDER=_profile(enabled=enabled),
                    run_once_svc_net_wireguard=True,
                )
                with self.subTest(mode=mode, meshes=meshes, enabled=enabled):
                    self.assertEqual(not enabled, _runs(include, variables))

    def test_disabling_removes_tunnel_and_table(self) -> None:
        firewall = load_yaml_any(FIREWALL_VARS)
        outer = next(task for task in _tasks(ABSENT) if "block" in task)
        variables = _role_vars()
        variables.update(
            {key: _trust_as_template(value) for key, value in outer["vars"].items()}
        )
        variables["wireguard_firewall"] = {
            key: _trust_as_template(value) for key, value in firewall.items()
        }
        block = next(task for task in outer["block"] if "block" in task)
        for exists, runs in (
            ((True, False), True),
            ((False, True), True),
            ((True, True), True),
            ((False, False), False),
        ):
            with self.subTest(exists=exists):
                self.assertEqual(runs, _runs(block, _leftovers(*exists)))
        steps = {_module(task): task for task in block["block"]}

        unit = steps[UNIT_MODULE][UNIT_MODULE]
        self.assertEqual(("stopped", False), (unit["state"], unit["enabled"]))
        self.assertEqual(_started_unit(variables), _evaluate(unit["name"], variables))

        removed = steps["ansible.builtin.file"]
        self.assertEqual("absent", removed["ansible.builtin.file"]["state"])
        found = next(task for task in outer["block"] if "ansible.builtin.stat" in task)
        self.assertEqual(found["loop"], removed["loop"])
        leftovers = [
            _evaluate(path, variables)
            for path in outer["vars"]["wireguard_provider_leftovers"]
        ]
        self.assertEqual(
            sorted(
                [
                    _evaluate("{{ WIREGUARD_PROVIDER_CONFIG }}", variables),
                    _evaluate(
                        "{{ wireguard_firewall.FIREWALL_FRAGMENT_FILE }}", variables
                    ),
                ]
            ),
            sorted(leftovers),
        )
        self.assertNotIn("{{", "".join(leftovers))

        table = steps["ansible.builtin.command"]
        argv = [
            _evaluate(word, variables)
            for word in table["ansible.builtin.command"]["argv"]
        ]
        self.assertEqual(_created_table(), argv[-2:])
        tolerated = {"rc": 1, "stderr": "Error: No such file or directory"}
        broken = {"rc": 1, "stderr": "Error: Operation not permitted"}
        for result, fails in (
            (tolerated, False),
            (broken, True),
            ({"rc": 0, "stderr": ""}, False),
        ):
            with self.subTest(result=result):
                self.assertEqual(
                    fails,
                    all(
                        _evaluate(condition, {"wireguard_provider_table": result}, True)
                        for condition in table["failed_when"]
                    ),
                )


if __name__ == "__main__":
    unittest.main()
