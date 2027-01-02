from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
FIXTURES = Path(__file__).parent / "fixtures" / "diagnose"
STARTUP = PROJECT_ROOT / "roles" / "sys-svc-compose" / "tasks" / "utils" / "startup"
BACKEND = PROJECT_ROOT / "roles" / "svc-stack" / "tasks" / "backend.yml"
FILTERS = PROJECT_ROOT / "roles" / "sys-svc-compose" / "filter_plugins"
PLANTED = "Pl4nted-Horse-Battery"
DEMO = "web-app-demo"
GAVE_UP = "exited 3 4 none 2026-01-01T00:00:00Z"
STEADY = "running 0 0 none 2026-01-01T00:00:00Z"
STARTS_BEFORE_REALIGN = "web-app-fider"
STARTS_AFTER_REALIGN = "web-app-listmonk"
WENT_ON = "THE DEPLOY WENT ON"
PORTS_ROLE = "svc-swarm-node"
PORTS_STEP = Path(PORTS_ROLE) / "tasks/utils/ingress_guard/refresh.yml"
PORTS_BOUND = "THE PORTS WERE BOUND"
STUB_LOOKUPS = {
    "ca_injected": False,
    "compose_external_networks": [],
    "stream_relay_networks": [],
}
STUB_LOOKUP = """from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [{answer!r}]
"""


def _inventory() -> dict:
    local = {
        "ansible_connection": "local",
        "ansible_python_interpreter": sys.executable,
    }
    hosts = {
        "mgr-01": local,
        "wrk-01": local,
        "wrk-02": {"ansible_connection": "ssh"},
    }
    return {"all": {"hosts": hosts}}


def _playbook(
    tasks: list[dict], state: str, variables: dict, handlers: list[dict], host: str
) -> list[dict]:
    """
    Args:
        tasks: the tasks of the play.
        state: the container state the stub engine answers with.
        variables: extra play variables.
        handlers: the handlers of the play.
        host: the host the play runs on.
    """
    return [
        {
            "hosts": host,
            "gather_facts": False,
            "any_errors_fatal": True,
            "vars": {
                "application_id": DEMO,
                "STACK_HOST": "mgr-01",
                **variables,
            },
            "vars_files": [
                str(PROJECT_ROOT / "group_vars" / "all" / name)
                for name in ("22_logging.yml", "24_stack.yml")
            ],
            "environment": {
                "FAKE_NODE": "{{ diagnose_node | default('mgr-01') }}",
                "FAKE_PLANTED": PLANTED,
                "FAKE_STATE": state,
                "FAKE_STUCK": "{{ fake_stuck | default('') }}",
            },
            "handlers": handlers,
            "tasks": [*tasks, {"ansible.builtin.debug": {"msg": WENT_ON}}],
        }
    ]


def _repository(work: Path) -> None:
    """
    Args:
        work: the playbook directory; it receives every role, the step that bounds
            the published ports as a stub after which the stack is stuck, and the
            lookups the handlers ask about a deployed host as stubs.
    """
    dump_yaml(
        work / "roles" / PORTS_STEP,
        [
            {"ansible.builtin.debug": {"msg": PORTS_BOUND}},
            {"ansible.builtin.file": {"path": "{{ fake_stuck }}", "state": "touch"}},
        ],
    )
    for role in (PROJECT_ROOT / "roles").iterdir():
        if role.name != PORTS_ROLE:
            (work / "roles" / role.name).symlink_to(role)
    (work / "lookup").mkdir()
    for name, answer in STUB_LOOKUPS.items():
        (work / "lookup" / f"{name}.py").write_text(STUB_LOOKUP.format(answer=answer))


def _play(
    tasks: list[dict],
    state: str,
    engine: str,
    host: str,
    handlers: tuple[dict, ...] = (),
    **variables: object,
) -> str:
    """
    Args:
        tasks: the tasks the manager of a stack with two workers runs, one of the
            workers gone.
        state: the container state the stub engine answers with.
        engine: the program that answers in place of docker.
        host: the host the play runs on.
        handlers: the handlers of the play.
        variables: extra play variables.

    Returns:
        The exit code of the play before its whole output.
    """
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for stub in ("compose", "container", "journalctl", "ssh"):
            (work / stub).symlink_to(FIXTURES / f"{stub}.sh")
        (work / "docker").symlink_to(str(shutil.which(engine)))
        _repository(work)
        dump_yaml(work / "inventory.yml", _inventory())
        play = _playbook(tasks, state, variables, [*handlers], host)
        dump_yaml(work / "play.yml", play)
        env = {
            **os.environ,
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_FILTER_PLUGINS": f"{PROJECT_ROOT / 'plugins' / 'filter'}:{FILTERS}",
            "ANSIBLE_LOOKUP_PLUGINS": f"{work / 'lookup'}:{PROJECT_ROOT / 'plugins' / 'lookup'}",
            "ANSIBLE_LOCAL_TEMP": str(work / "local"),
            "ANSIBLE_REMOTE_TEMP": str(work / "remote"),
            "ANSIBLE_NOCOLOR": "1",
            "PATH": os.pathsep.join(
                [str(work), str(PLAYBOOK.parent), os.environ["PATH"]]
            ),
        }
        done = subprocess.run(
            [str(PLAYBOOK), "-i", str(work / "inventory.yml"), str(work / "play.yml")],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
    return f"rc={done.returncode}\n{done.stdout}{done.stderr}"


def _mark_as_pulled(instance: Path, locks: Path) -> None:
    """
    Args:
        instance: the directory of the compose project.
        locks: the folder of the pull locks; it receives the lock of the project,
            because pull.py without it calls the engine as /usr/bin/compose, past
            the stub.
    """
    key = hashlib.sha1(f"{instance}/".encode(), usedforsecurity=False).hexdigest()
    (locks / f"{key}.lock").touch()


def _flush(handler: dict) -> list[dict]:
    """
    Args:
        handler: a handler of the play.

    Returns:
        The tasks that notify it and run it at once.
    """
    notify = {
        "ansible.builtin.debug": {},
        "changed_when": True,
        "notify": handler["name"],
    }
    return [notify, {"meta": "flush_handlers"}]


@unittest.skipUnless(PLAYBOOK.is_file(), "ansible-playbook is required")
class TestDiagnoseRuns(unittest.TestCase):
    def _swarm(self, **variables: str) -> str:
        return _play(
            [
                {
                    "ansible.builtin.include_tasks": {
                        "file": str(STARTUP / "diagnose.yml"),
                        "apply": {"run_once": True},
                    },
                    "vars": {
                        "diagnose_subject": "the swarm stack 'demo'",
                        "diagnose_gate": {"stderr": "not converged: demo_web\n"},
                        "diagnose_targets": [
                            "label=com.docker.swarm.service.name=demo_web"
                        ],
                        "diagnose_nodes": ["mgr-01", "wrk-01", "wrk-02"],
                    },
                }
            ],
            STEADY,
            engine="false",
            host="mgr-01",
            **variables,
        )

    def test_an_unreachable_manager_keeps_the_lines_of_the_workers(self) -> None:
        output = self._swarm(STACK_HOST="wrk-02")
        self.assertIn("the swarm stack 'demo' did not come up.", output)
        self.assertIn("cannot open the configuration on wrk-01", output)
        self.assertNotIn("THE DEPLOY WENT ON", output)

    def test_a_failed_swarm_gate_ends_with_the_lines_of_every_node(self) -> None:
        output = self._swarm()
        self.assertNotIn("rc=0\n", output)
        self.assertNotIn("THE DEPLOY WENT ON", output)
        for line in (
            "the swarm stack 'demo' did not come up.",
            "not converged: demo_web",
            "exit=3 message=started",
            "node wrk-01",
            "/demo_web.1.wrk-01 state=exited exit=3",
            "cannot open the configuration on wrk-01",
            "DB_PASSWORD=[REDACTED]",
            "node wrk-02",
            "not reachable, so nothing was read there",
        ):
            with self.subTest(line=line):
                self.assertIn(line, output)
        self.assertNotIn("node mgr-01", output)
        self.assertNotIn(PLANTED, output)

    def test_the_swarm_handler_stops_a_stack_that_does_not_converge(self) -> None:
        gate = {
            "name": "gate",
            "ansible.builtin.include_tasks": str(STARTUP / "converged.yml"),
        }
        for engine, goes_on in (("true", True), ("false", False)):
            with self.subTest(engine=engine):
                output = _play(
                    _flush(gate),
                    STEADY,
                    host="mgr-01",
                    handlers=(gate,),
                    engine=engine,
                    swarm_deploy_result={"stdout_lines": []},
                    swarm_stack_converge_retries=1,
                    swarm_stack_fatal_grace=1,
                )
                self.assertEqual(goes_on, "rc=0\n" in output)
                self.assertEqual(goes_on, "THE DEPLOY WENT ON" in output)
                self.assertEqual(
                    goes_on,
                    "the swarm stack 'demo' of web-app-demo did not come up"
                    not in output,
                )

    def _steady(self, role: str, state: str, up_failed: bool, in_handler: bool) -> str:
        look = {
            "name": "look",
            "ansible.builtin.include_tasks": str(STARTUP / "steady.yml"),
            "vars": {
                "steady_node": "wrk-01",
                "steady_up_failed": up_failed,
                "steady_in_handler": in_handler,
            },
        }
        return _play(
            _flush(look) if in_handler else [look],
            state,
            engine="false",
            host="mgr-01",
            handlers=(look,),
            diagnose_node="wrk-01",
            application_id=role,
            DIR_COMPOSITIONS="/opt/compose/",
        )

    def test_a_compose_project_that_runs_lets_the_deploy_go_on(self) -> None:
        output = self._steady(DEMO, STEADY, up_failed=False, in_handler=False)
        self.assertIn("rc=0\n", output)
        self.assertIn("THE DEPLOY WENT ON", output)

    def test_a_compose_container_that_gave_up_fails_the_deploy(self) -> None:
        output = self._steady(DEMO, GAVE_UP, up_failed=False, in_handler=False)
        self.assertNotIn("THE DEPLOY WENT ON", output)
        self.assertIn("the compose project 'demo' of web-app-demo", output)
        self.assertIn("demo_web ended with exit code 3 after 4 restarts", output)
        self.assertIn("cannot open the configuration on wrk-01", output)
        self.assertNotIn(PLANTED, output)

    def test_a_role_that_repairs_its_start_later_is_left_to_it(self) -> None:
        settings = PROJECT_ROOT / "roles/sys-svc-compose" / ROLE_FILE_META_SERVICES
        steady = load_yaml_any(str(settings))["svc-compose"]["steady"]
        for role in steady["repaired_later"]:
            with self.subTest(role=role):
                self.assertTrue((PROJECT_ROOT / "roles" / role).is_dir())
                output = self._steady(role, GAVE_UP, up_failed=False, in_handler=True)
                self.assertIn("THE DEPLOY WENT ON", output)
                output = self._steady(role, GAVE_UP, up_failed=True, in_handler=True)
                self.assertIn("ended with exit code 3 after 4 restarts", output)

    def test_a_dedicated_postgres_is_realigned_before_its_app_is_judged(self) -> None:
        for role, in_handler, up_failed, goes_on in (
            (STARTS_BEFORE_REALIGN, True, False, True),
            (STARTS_BEFORE_REALIGN, True, True, False),
            (STARTS_BEFORE_REALIGN, False, False, False),
            (STARTS_AFTER_REALIGN, True, False, False),
        ):
            with self.subTest(role=role, in_handler=in_handler, up_failed=up_failed):
                output = self._steady(role, GAVE_UP, up_failed, in_handler)
                self.assertEqual(goes_on, "THE DEPLOY WENT ON" in output)
                self.assertEqual(goes_on, "with exit code 3 after 4" not in output)

    def _stack(self, role: str, state: str, mode: str) -> str:
        """
        Args:
            role: the consumer whose compose project the stack starts itself.
            state: the state its container has after the start.
            mode: the deploy mode.

        Returns:
            The output of the look the compose handlers take, and of all the
            backend of svc-stack does from its flush on.
        """
        look = {
            "name": "look",
            "ansible.builtin.include_tasks": str(STARTUP / "steady.yml"),
            "vars": {
                "steady_node": "wrk-01",
                "steady_up_failed": False,
                "steady_in_handler": True,
            },
        }
        backend = load_yaml_any(str(BACKEND))
        flush = next(
            index
            for index, task in enumerate(backend)
            if task.get("meta") == "flush_handlers"
        )
        return _play(
            [_flush(look)[0], *backend[flush:]],
            state,
            engine="false",
            host="wrk-01",
            handlers=(look,),
            diagnose_node="wrk-01",
            application_id=role,
            stack_backend_flush=True,
            DEPLOYMENT_MODE=mode,
            DIR_COMPOSITIONS="/opt/compose/",
            MASK_CREDENTIALS_IN_LOGS=False,
            STACK_HOST="wrk-01",
        )

    def test_a_flushed_app_is_judged_once_its_postgres_is_realigned(self) -> None:
        for state, mode, goes_on in (
            (GAVE_UP, "compose", False),
            (STEADY, "compose", True),
            (GAVE_UP, "swarm", True),
        ):
            with self.subTest(state=state, mode=mode):
                output = self._stack(STARTS_BEFORE_REALIGN, state, mode)
                self.assertEqual(goes_on, "rc=0\n" in output, output)
                self.assertEqual(goes_on, WENT_ON in output)
                self.assertEqual(goes_on, "with exit code 3 after 4" not in output)

    def test_an_app_without_a_postgres_is_judged_in_the_handler(self) -> None:
        output = self._steady(DEMO, GAVE_UP, up_failed=False, in_handler=True)
        self.assertIn("demo_web ended with exit code 3 after 4 restarts", output)

    def _deploy(
        self, mode: str, topic: str, empty_source: bool = False, stuck: bool = False
    ) -> str:
        """
        Args:
            mode: the deploy mode, which selects the handler file of the role.
            topic: the handler topic a role notifies.
            empty_source: whether the settings file a service mounts is empty.
            stuck: whether the swarm service misses its replica from the start;
                otherwise it loses it once the published ports are bound.
        """
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            instance = site / entity_name(STARTS_AFTER_REALIGN)
            instance.mkdir()
            settings = instance / "settings.yml"
            settings.write_text("" if empty_source else "mode: demo\n")
            dump_yaml(
                instance / "compose.yml",
                {
                    "services": {"web": {"configs": ["settings"]}},
                    "configs": {"settings": {"file": str(settings)}},
                },
            )
            locks = site / "locks"
            locks.mkdir()
            _mark_as_pulled(instance, locks)
            if stuck:
                (site / "stuck").touch()
            return _play(
                [
                    {
                        "ansible.builtin.include_role": {
                            "name": "sys-svc-compose",
                            "tasks_from": "none.yml",
                            "handlers_from": "main",
                        }
                    },
                    *_flush({"name": topic}),
                ],
                GAVE_UP,
                engine=str(FIXTURES / "docker.sh"),
                host="wrk-01",
                application_id=STARTS_AFTER_REALIGN,
                compose_service_up_targets=["web"],
                diagnose_node="wrk-01",
                fake_stuck=str(site / "stuck"),
                swarm={"registry": {"host": ""}},
                swarm_stack_converge_retries=1,
                swarm_stack_fatal_grace=1,
                DEPLOYMENT_MODE=mode,
                DIR_COMPOSE_PULL_LOCK=str(locks),
                DIR_COMPOSITIONS=f"{site}/",
                DOCKER_IN_CONTAINER=False,
                IS_STACK_HOST=True,
                IS_SWARM_MODE=mode == "swarm",
                MASK_CREDENTIALS_IN_LOGS=False,
                STACK_HOST="wrk-01",
                STORAGE_CONSTRAINED=False,
                TIMEOUT_FACTOR=60,
                VALIDATE=False,
            )

    def test_every_compose_topic_ends_a_failed_up_with_a_diagnosis(self) -> None:
        for topic in ("compose-up", "container-recreate", "compose-service-up"):
            with self.subTest(topic=topic):
                output = self._deploy("compose", topic)
                self.assertIn("not ready: compose up failed for listmonk", output)
                self.assertIn("cannot open the configuration on wrk-01", output)
                self.assertNotIn(WENT_ON, output)
                self.assertNotIn(PLANTED, output)

    def test_an_empty_source_file_stops_every_topic_before_the_start(self) -> None:
        for mode, topic in (
            ("compose", "compose-up"),
            ("compose", "container-recreate"),
            ("compose", "compose-service-up"),
            ("swarm", "compose-up"),
        ):
            with self.subTest(mode=mode, topic=topic):
                output = self._deploy(mode, topic, empty_source=True, stuck=True)
                self.assertIn("service web: the file", output)
                self.assertNotIn("did not come up", output)
                self.assertNotIn(WENT_ON, output)

    def test_the_swarm_handlers_look_before_and_after_the_ports_are_bound(self) -> None:
        for stuck in (True, False):
            with self.subTest(stuck_from_the_start=stuck):
                output = self._deploy("swarm", "compose-up", stuck=stuck)
                self.assertEqual(not stuck, PORTS_BOUND in output)
                self.assertIn(
                    "the swarm stack 'listmonk' of web-app-listmonk did not come up",
                    output,
                )
                self.assertIn("cannot open the configuration on wrk-01", output)
                self.assertNotIn(WENT_ON, output)
                self.assertNotIn(PLANTED, output)


if __name__ == "__main__":
    unittest.main()
