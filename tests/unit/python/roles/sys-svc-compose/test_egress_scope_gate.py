from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.networks.render import BRIDGE_NAME_OPTION
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

COMPOSE = PROJECT_ROOT / "roles" / "sys-svc-compose"
COMPOSE_VARS = COMPOSE / ROLE_FILE_VARS_MAIN
HANDLERS = COMPOSE / "handlers" / "compose.yml"
FILES = COMPOSE / "tasks" / "04_files.yml"
WRAPPER = COMPOSE / "files" / "python" / "compose.py"
RENDERED = "roles/sys-svc-compose/tasks/utils/scope/rendered.yml"
RUNNING = "tasks/utils/scope/running.yml"
OWN = "agent"
BRIDGE = "wgs0123456789ab"
SUBNET = "192.168.240.0/24"
COMPOSITIONS = "/opt/compose/"
CA_FILES = ["/etc/x/ca/root-ca.crt", "/usr/local/bin/ca-trust-wrapper"]
SCOPE = {
    OWN: {
        "bridge": BRIDGE,
        "subnet": SUBNET,
        "writable": [f"{COMPOSITIONS}{OWN}/config/", f"{COMPOSITIONS}{OWN}/volumes/"],
        "readable": [f"{COMPOSITIONS}{OWN}/", *CA_FILES],
    }
}
VERSION_FLOOR = PROJECT_ROOT / "group_vars" / "all" / "21_wireguard.yml"
DNS = ["10.128.0.1"]
SCOPED = {"container_bridge_name": BRIDGE}
UNSCOPED = {"container_bridge_name": ""}
OMIT = "__omit_place_holder__"
STAGE = "/tmp/ansible.x.scope"

filter_loader.add_directory(f"{PROJECT_ROOT}/plugins/filter")


def _evaluate(expression: Any, variables: dict, conditional: bool = False) -> Any:
    templar = Templar(loader=DataLoader(), variables=variables)
    trusted = _trust_as_template(expression)
    if conditional:
        return templar.evaluate_conditional(trusted)
    return templar.template(trusted)


def _runs(task: dict, variables: dict) -> bool:
    when = task.get("when", [])
    conditions = [when] if isinstance(when, str) else list(when)
    return all(_evaluate(condition, variables, True) for condition in conditions)


def _with_vars(variables: dict, *tasks: dict) -> dict:
    merged = dict(variables)
    for task in tasks:
        merged.update(
            {k: _trust_as_template(v) for k, v in task.get("vars", {}).items()}
        )
    return merged


def _handlers() -> list[dict]:
    return load_yaml_any(str(HANDLERS))


def _handler(path: str) -> tuple[int, dict]:
    return next(
        (index, handler)
        for index, handler in enumerate(_handlers())
        if path in str(handler.get("ansible.builtin.include_tasks", ""))
    )


def _tolerance(handler: dict, scope: dict) -> Any:
    return _evaluate(handler.get("ignore_errors", False), scope)


def _deferred_fail_index() -> int:
    (index,) = [
        index
        for index, handler in enumerate(_handlers())
        if "ansible.builtin.fail" in handler
    ]
    return index


def _defers(handler: dict, deferred: dict) -> bool:
    register = handler.get("register")
    if not register:
        return False
    return _runs(deferred, {register: {"rc": 1, "failed": True}, **SCOPED})


def _up_indexes() -> list[int]:
    handlers = _handlers()
    deferred = handlers[_deferred_fail_index()]
    return [
        index
        for index, handler in enumerate(handlers)
        if _tolerance(handler, SCOPED) != _tolerance(handler, UNSCOPED)
        or _defers(handler, deferred)
    ]


def _marker_indexes() -> list[int]:
    return [
        index
        for index, handler in enumerate(_handlers())
        if handler.get("ansible.builtin.file", {}).get("state") == "absent"
    ]


def _config_lookup(config: dict) -> Any:
    def lookup(plugin: str, application: str, path: str, default: Any) -> Any:
        if plugin != "config":
            raise KeyError(plugin)
        node = config.get(application, {})
        for part in path.split("."):
            node = node.get(part, {}) if isinstance(node, dict) else {}
        return node or default

    return lookup


def _scope(bridge: str = BRIDGE, **service: Any) -> dict:
    return {
        "services": {"app": {"dns": DNS, **service}},
        "networks": {
            "default": {
                "name": OWN,
                "driver_opts": {BRIDGE_NAME_OPTION: bridge},
                "ipam": {"config": [{"subnet": SUBNET}]},
            }
        },
    }


def _inspected_network(bridge: str = BRIDGE) -> dict:
    return {
        "Name": OWN,
        "Driver": "bridge",
        "Options": {BRIDGE_NAME_OPTION: bridge},
        "IPAM": {"Config": [{"Subnet": SUBNET}]},
    }


def _container(mode: str = OWN, dns: list[str] = DNS, network: str = OWN) -> dict:
    return {
        "Id": "c0",
        "Name": "/agent-app",
        "HostConfig": {"NetworkMode": mode, "Dns": dns},
        "NetworkSettings": {"Networks": {network: {"Gateway": "192.168.101.1"}}},
    }


def _write_block() -> dict:
    return next(task for task in load_yaml_any(str(FILES)) if "block" in task)


def _included(index: int) -> list[dict]:
    include = _write_block()["block"][index]["ansible.builtin.include_tasks"]
    return load_yaml_any(str(FILES.parent / include))


def _stage() -> list[dict]:
    return _included(0)


def _final_writes() -> list[dict]:
    return [task for task in _included(1) if "stack_host_template" in task]


class TestWriteGate(unittest.TestCase):
    def _variables(self, scoped: dict) -> dict:
        return _with_vars(
            {
                **scoped,
                "ansible_check_mode": False,
                "omit": OMIT,
                "compose_scope_stage": {"path": STAGE},
            },
            _write_block(),
        )

    def test_the_staged_project_is_vetted_before_any_final_write(self) -> None:
        stage, *writes = _write_block()["block"]
        self.assertTrue(_runs(stage, self._variables(SCOPED)))
        self.assertTrue(writes)
        self.assertNotIn("rescue", _write_block())

    def test_a_final_write_lands_only_byte_identical_to_the_vetted_stage(
        self,
    ) -> None:
        variables = self._variables(SCOPED)
        staged = {
            _evaluate(task["stack_host_template"]["dest"], variables)
            for task in _stage()
            if "stack_host_template" in task
        }
        for task in _final_writes():
            validate = _evaluate(task["stack_host_template"]["validate"], variables)
            with self.subTest(validate=validate):
                command = shlex.split(validate)
                self.assertEqual(["cmp", "-s", "%s"], command[:3])
                self.assertTrue(command[3].startswith(STAGE))
                self.assertIn(command[3], staged)

    def test_a_differing_render_is_refused_by_the_validation(self) -> None:
        validate = _evaluate(
            _final_writes()[-1]["stack_host_template"]["validate"],
            self._variables(SCOPED),
        )
        with tempfile.TemporaryDirectory() as tmp:
            vetted, same, other = (Path(tmp) / name for name in ("v", "s", "o"))
            vetted.write_text("services: {}\n")
            same.write_text("services: {}\n")
            other.write_text("services: {app: {network_mode: host}}\n")
            command = [*shlex.split(validate)[:3], str(vetted)]
            for candidate, code in ((same, 0), (other, 1)):
                with self.subTest(candidate=candidate.name):
                    argv = [part.replace("%s", str(candidate)) for part in command]
                    self.assertEqual(code, subprocess.run(argv, check=False).returncode)

    def test_a_role_without_a_scope_writes_as_before(self) -> None:
        variables = self._variables(UNSCOPED)
        self.assertFalse(_runs(_write_block()["block"][0], variables))
        for task in _final_writes():
            with self.subTest(dest=task["stack_host_template"]["dest"]):
                self.assertEqual(
                    OMIT,
                    _evaluate(task["stack_host_template"]["validate"], variables),
                )


class TestWiring(unittest.TestCase):
    def test_the_rendered_check_precedes_and_the_running_check_follows_every_up(
        self,
    ) -> None:
        rendered, _ = _handler(RENDERED)
        running, _ = _handler(RUNNING)
        ups = _up_indexes()
        self.assertTrue(ups)
        self.assertLess(rendered, min(ups))
        self.assertGreater(running, max(ups))

    def test_only_a_scoped_role_is_checked(self) -> None:
        for path in (RENDERED, RUNNING):
            _, handler = _handler(path)
            with self.subTest(path=path):
                self.assertFalse(_runs(handler, UNSCOPED))
                self.assertTrue(_runs(handler, SCOPED))

    def test_the_gate_checks_the_role_against_its_own_network_and_resolvers(
        self,
    ) -> None:
        variables = {"COMPOSE_EGRESS_SCOPE": SCOPE, "container_dns": DNS}
        stage = _stage()[-1]
        for label, handed in {
            RENDERED: _handler(RENDERED)[1]["vars"],
            RUNNING: _handler(RUNNING)[1]["vars"],
            "write time": stage["vars"],
        }.items():
            with self.subTest(label):
                self.assertEqual(
                    SCOPE, _evaluate(handed["egress_scope_own"], variables)
                )
                self.assertEqual(DNS, _evaluate(handed["egress_scope_dns"], variables))

    def test_the_role_s_scope_is_its_network_bridge_name_and_subnet(self) -> None:
        declared = load_yaml_any(str(COMPOSE_VARS))
        application = "web-app-agent"
        variables = {
            "application_id": application,
            "container_bridge_name": BRIDGE,
            "lookup": _config_lookup(
                {application: {"networks": {"local": {"subnet": SUBNET}}}}
            ),
            "DIR_COMPOSITIONS": COMPOSITIONS,
            "CA_TRUST_HOST_FILES": CA_FILES,
        }
        self.assertEqual(SCOPE, _evaluate(declared["COMPOSE_EGRESS_SCOPE"], variables))


class TestFailedUp(unittest.TestCase):
    def test_a_scoped_role_s_up_never_stops_the_play_before_the_check(
        self,
    ) -> None:
        ups = _up_indexes()
        self.assertTrue(ups)
        for index in ups:
            up = _handlers()[index]
            with self.subTest(up=up["register"]):
                self.assertIs(True, _tolerance(up, SCOPED))
                self.assertIs(False, _tolerance(up, UNSCOPED))

    def test_a_scoped_role_fails_its_up_only_after_the_check(self) -> None:
        handlers = _handlers()
        deferred = handlers[_deferred_fail_index()]
        self.assertGreater(_deferred_fail_index(), _handler(RUNNING)[0])
        exited = {"rc": 1, "failed": True}
        timed_out = {"failed": True, "msg": "timed out", "timedout": {"frame": ""}}
        for register in (handlers[index]["register"] for index in _up_indexes()):
            with self.subTest(register=register):
                self.assertTrue(_runs(deferred, {register: exited, **SCOPED}))
                self.assertTrue(_runs(deferred, {register: timed_out, **SCOPED}))
                self.assertFalse(_runs(deferred, {register: exited, **UNSCOPED}))
                passed = {register: {"rc": 0, "changed": True}, **SCOPED}
                self.assertFalse(_runs(deferred, passed))

    def test_the_pending_marker_of_a_scoped_role_outlives_a_refusal(self) -> None:
        handlers = _handlers()
        markers = _marker_indexes()
        paths = {
            str(handlers[index]["ansible.builtin.file"]["path"]) for index in markers
        }
        self.assertEqual(1, len(paths))
        (scoped,) = [index for index in markers if _runs(handlers[index], SCOPED)]
        (plain,) = [index for index in markers if _runs(handlers[index], UNSCOPED)]
        self.assertGreater(scoped, _deferred_fail_index())
        self.assertLess(plain, _handler(RUNNING)[0])


def _rendered_refused(config: dict) -> bool:
    fail = load_yaml_any(str(PROJECT_ROOT / RENDERED))[-1]
    variables = _with_vars(
        {
            "egress_scope_config": {"stdout": json.dumps(config)},
            "egress_scope_own": SCOPE,
            "egress_scope_dns": DNS,
        },
        fail,
    )
    return _runs(fail, variables)


class TestRenderedGate(unittest.TestCase):
    def _refused(self, config: dict) -> bool:
        return _rendered_refused(config)

    def test_an_engine_or_compose_below_the_floor_stops_the_gate(self) -> None:
        tasks = load_yaml_any(str(PROJECT_ROOT / RENDERED))
        render = next(task for task in tasks if "environment" in task)
        guard = next(task for task in tasks if "ansible.builtin.assert" in task)
        self.assertLess(tasks.index(guard), tasks.index(render))
        floor = load_yaml_any(str(VERSION_FLOOR))["CONTAINER_SCOPE_MIN_VERSIONS"]
        for engine, compose, passes in (
            ("28.1.1", "2.19.1", False),
            ("28.1.1", "v2.32.4", False),
            ("28.1.1", "2.33.0", False),
            ("28.1.1", "v2.34.9", False),
            ("27.5.1", "2.35.0", False),
            ("28.0.0", "v2.35.0", True),
            ("29.0.1", "2.40.3\n", True),
        ):
            with self.subTest(engine=engine, compose=compose):
                variables = {
                    "egress_scope_engine_version": {
                        "stdout": json.dumps({"Server": {"Version": engine}})
                    },
                    "egress_scope_compose_version": {"stdout": compose},
                    "CONTAINER_SCOPE_MIN_VERSIONS": floor,
                }
                self.assertEqual(
                    passes,
                    all(
                        _evaluate(that, variables, True)
                        for that in guard["ansible.builtin.assert"]["that"]
                    ),
                )

    def test_a_failed_render_names_its_exit_code_but_never_its_output(
        self,
    ) -> None:
        tasks = load_yaml_any(str(PROJECT_ROOT / RENDERED))
        render = next(task for task in tasks if "environment" in task)
        named = tasks[tasks.index(render) + 1]
        secret = "s3cr3t-pa$$word"
        for stderr in (
            f"invalid interpolation format for services.app.environment: {secret}",
            "unknown flag: --no-env-resolution",
            secret,
        ):
            with self.subTest(stderr=stderr):
                failed = {"rc": 15, "stdout": secret, "stderr": stderr}
                variables = _with_vars(
                    {
                        "egress_scope_config": failed,
                        "application_id": OWN,
                        "egress_scope_dir": STAGE,
                    },
                    named,
                )
                self.assertTrue(_runs(named, variables))
                msg = _evaluate(named["ansible.builtin.fail"]["msg"], variables)
                self.assertNotIn(secret, msg)
                self.assertIn("15", msg)
        passed = {"egress_scope_config": {"rc": 0, "stdout": "{}", "stderr": ""}}
        self.assertFalse(_runs(named, _with_vars(passed, named)))

    def test_a_service_inside_its_scope_starts(self) -> None:
        self.assertFalse(self._refused(_scope()))
        inside = [f"{COMPOSITIONS}{OWN}/volumes/data:/data", f"{CA_FILES[0]}:/ca:ro"]
        self.assertFalse(self._refused(_scope(volumes=inside)))

    def test_a_service_that_would_leave_its_scope_never_starts(self) -> None:
        for label, service in {
            "host mode from a lookup": {"network_mode": "host"},
            "a toggled sidecar without dns": {"dns": None},
            "a shared network": {"networks": {"default": {}, "redis": {}}},
            "the engine socket": {"volumes": ["/var/run/docker.sock:/s"]},
            "the engine's directory": {"volumes": ["/var/run:/s"]},
            "a dangerous capability": {"cap_add": ["SYS_ADMIN"]},
            "a bind of /etc": {"volumes": ["/etc:/host-etc:ro"]},
            "another container's volumes": {"volumes_from": ["db"]},
            "a writable CA wrapper": {"volumes": [f"{CA_FILES[1]}:/w"]},
            "a writable instance root": {"volumes": [f"{COMPOSITIONS}{OWN}/:/i"]},
            "an unknown key": {"storage_opt": {"size": "1G"}},
        }.items():
            with self.subTest(label):
                self.assertTrue(self._refused(_scope(**service)))
        self.assertTrue(self._refused(_scope(bridge="br-renamed")))


def _compose_runs() -> bool:
    if shutil.which("docker") is None:
        return False
    probe = subprocess.run(
        ["docker", "compose", "version"], capture_output=True, check=False
    )
    return probe.returncode == 0


class TestRenderedEnvFile(unittest.TestCase):
    def _wrapper_cmd(self, instance: Path) -> list[str]:
        tasks = load_yaml_any(str(PROJECT_ROOT / RENDERED))
        argv = next(task for task in tasks if "environment" in task)[
            "ansible.builtin.command"
        ]["argv"]
        values = {
            "--chdir": str(instance),
            "--project-directory": str(instance),
            "--project": OWN,
        }
        resolved = [
            values[argv[i - 1]] if "{{" in str(arg) else str(arg)
            for i, arg in enumerate(argv)
        ]
        spec = spec_from_file_location("compose_wrapper", WRAPPER)
        wrapper = module_from_spec(spec)
        spec.loader.exec_module(wrapper)
        captured: list[list[str]] = []
        with (
            mock.patch.object(sys, "argv", resolved),
            mock.patch.object(wrapper.os, "execvp", lambda _, c: captured.append(c)),
        ):
            wrapper.main()
        return captured[0]

    def _instance(self, root: str, env_file: list[str]) -> Path:
        instance = Path(root)
        service = {"image": "alpine", "dns": DNS, "profiles": ["optional"]}
        if env_file:
            service["env_file"] = env_file
        network = _scope()["networks"]["default"]
        (instance / "compose.yml").write_text(
            json.dumps({"services": {"app": service}, "networks": {"default": network}})
        )
        return instance

    def test_the_files_compose_renders_keep_the_env_files(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            cmd = self._wrapper_cmd(self._instance(root, ["/etc/shadow"]))
            files = [cmd[i + 1] for i, arg in enumerate(cmd) if arg == "-f"]
            env_files = [
                entry
                for path in files
                for service in load_yaml_any(path)["services"].values()
                for entry in service.get("env_file") or []
            ]
            self.assertEqual(["/etc/shadow"], env_files)

    @unittest.skipUnless(_compose_runs(), "needs the docker compose CLI")
    def test_a_host_env_file_is_refused_through_the_wrapper(self) -> None:
        tasks = load_yaml_any(str(PROJECT_ROOT / RENDERED))
        task_env = next(task for task in tasks if "environment" in task)["environment"]
        for env_file, refused in (([], False), (["/etc/shadow"], True)):
            with (
                self.subTest(env_file=env_file),
                tempfile.TemporaryDirectory() as root,
            ):
                cmd = self._wrapper_cmd(self._instance(root, env_file))
                rendered = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    check=True,
                    env={**os.environ, **task_env},
                )
                self.assertEqual(
                    refused, _rendered_refused(json.loads(rendered.stdout))
                )


class TestRunningCheck(unittest.TestCase):
    def _check(
        self, containers: list[dict], bridge: str = BRIDGE
    ) -> tuple[bool, list[str]]:
        _listed, block = load_yaml_any(str(PROJECT_ROOT / RUNNING))
        check = _evaluate(
            block["ansible.builtin.include_tasks"], {"playbook_dir": str(PROJECT_ROOT)}
        )
        _, networks_task, volumes_task, refusal = load_yaml_any(check)
        remove, _fail = refusal["block"]
        variables = _with_vars(
            {
                "egress_scope_listed": {
                    "results": [
                        {"stdout_lines": [f"c{i}" for i in range(len(containers))]}
                    ]
                },
                "egress_scope_inspected": {"stdout": json.dumps(containers)},
                "egress_scope_networks_inspected": {
                    "stdout": json.dumps([_inspected_network(bridge)])
                },
                "egress_scope_volumes_inspected": {"skipped": True},
                "egress_scope_own": SCOPE,
                "egress_scope_dns": DNS,
            },
            block,
            networks_task,
            volumes_task,
            refusal,
        )
        refused = _runs(block, variables) and _runs(refusal, variables)
        argv = _evaluate(remove["ansible.builtin.command"]["argv"], variables)
        return refused, argv

    def test_a_container_inside_its_scope_passes(self) -> None:
        self.assertFalse(self._check([_container()])[0])
        self.assertFalse(self._check([])[0])

    def test_a_container_that_left_its_scope_is_removed_and_refused(self) -> None:
        for label, container in {
            "host mode": _container("host"),
            "the host's resolvers": _container(dns=[]),
            "the docker bridge": _container("bridge", network="bridge"),
        }.items():
            with self.subTest(label):
                refused, argv = self._check([container])
                self.assertTrue(refused)
                self.assertEqual(["docker", "rm", "--force", "c0"], argv)
        refused, argv = self._check([_container()], bridge="br-renamed")
        self.assertTrue(refused)
        self.assertEqual(["docker", "rm", "--force", "c0"], argv)


KILLSWITCH = "roles/sys-svc-compose/tasks/utils/scope/killswitch.yml"


class TestKillswitchCoverage(unittest.TestCase):
    def _covered(self, rc: int, stdout: str, bridge: str = "wgs0123456789ab") -> bool:
        task = next(
            task
            for task in load_yaml_any(str(PROJECT_ROOT / KILLSWITCH))
            if "ansible.builtin.assert" in task
        )
        variables = _with_vars(
            {
                "egress_scope_killswitch": {"rc": rc, "stdout": stdout},
                "container_bridge_name": bridge,
            },
            task,
        )
        return all(
            _evaluate(that, variables, True)
            for that in task["ansible.builtin.assert"]["that"]
        )

    @staticmethod
    def _listing(*elements: str) -> str:
        scope = {"family": "inet", "name": "scope_ifaces", "type": "ifname"}
        if elements:
            scope["elem"] = list(elements)
        return json.dumps({"nftables": [{"metainfo": {}}, {"set": scope}]})

    def test_a_bridge_the_killswitch_covers_starts(self) -> None:
        self.assertTrue(self._covered(0, self._listing("agentbr0", "wgs0123456789ab")))
        lone = {"set": {"name": "scope_ifaces", "elem": "wgs0123456789ab"}}
        self.assertTrue(self._covered(0, json.dumps({"nftables": [lone]})))

    def test_a_bridge_without_killswitch_coverage_never_starts(self) -> None:
        for label, (rc, stdout) in {
            "another bridge only": (0, self._listing("agentbr0")),
            "an empty set": (0, self._listing()),
            "no killswitch table": (1, ""),
        }.items():
            with self.subTest(label):
                self.assertFalse(self._covered(rc, stdout))

    def test_the_coverage_check_precedes_the_render(self) -> None:
        tasks = load_yaml_any(str(PROJECT_ROOT / RENDERED))
        render = next(task for task in tasks if "environment" in task)
        include = next(
            task
            for task in tasks
            if KILLSWITCH in str(task.get("ansible.builtin.include_tasks", ""))
        )
        self.assertLess(tasks.index(include), tasks.index(render))


if __name__ == "__main__":
    unittest.main()
