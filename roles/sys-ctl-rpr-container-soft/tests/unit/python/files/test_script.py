import re
import tempfile
import types
import unittest
import unittest.mock as mock
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from . import PROJECT_ROOT


def load_script_module():
    """
    Import the script under test from roles/sys-ctl-rpr-container-soft/files/python/script.py
    """
    script_path = (
        PROJECT_ROOT
        / "roles"
        / "sys-ctl-rpr-container-soft"
        / "files"
        / "python"
        / "script.py"
    )
    if not script_path.exists():
        raise FileNotFoundError(f"script.py not found at {script_path}")
    spec = spec_from_file_location("rpr_soft_script", str(script_path))
    mod = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)  # type: ignore[attr-defined]
    return mod


class TestRepairDockerSoft(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = load_script_module()

    def test_normalize_services_arg(self):
        s = self.script
        self.assertEqual(
            s.normalize_services_arg(["svc-a.service", " ", "svc-b.service"], None),
            ["svc-a.service", "svc-b.service"],
        )
        self.assertEqual(
            s.normalize_services_arg(None, "svc-a.service   svc-b.service"),
            ["svc-a.service", "svc-b.service"],
        )
        self.assertEqual(
            s.normalize_services_arg(
                None, "svc-a.service, svc-b.service, svc-c.service"
            ),
            ["svc-a.service", "svc-b.service", "svc-c.service"],
        )
        self.assertEqual(s.normalize_services_arg([], ""), [])

    def test_wait_while_manipulation_running_respects_timeout(self):
        s = self.script
        calls = {"checks": 0, "sleeps": 0}
        t = {"now": 0}

        def fake_run(cmd, shell, check):
            self.assertIn("systemctl is-active --quiet", cmd)
            self.assertFalse(check)
            calls["checks"] += 1
            return types.SimpleNamespace(returncode=0)

        def fake_sleep(_secs):
            calls["sleeps"] += 1

        def fake_time():
            t["now"] += 610
            return t["now"]

        old_run = s.subprocess.run
        old_sleep = s.time.sleep
        old_time = s.time.time
        try:
            s.subprocess.run = fake_run
            s.time.sleep = fake_sleep
            s.time.time = fake_time

            s.wait_while_manipulation_running(
                ["svc-a", "svc-b"], waiting_time=600, timeout=1200
            )

            self.assertGreaterEqual(calls["sleeps"], 1)
            self.assertGreaterEqual(calls["checks"], 1)
        finally:
            s.subprocess.run = old_run
            s.time.sleep = old_sleep
            s.time.time = old_time

    def test_main_restarts_and_counts_errors_and_wrapper_usage(self):
        s = self.script
        cmd_log = []

        def fake_print_bash(cmd):
            cmd_log.append(cmd)

            if "--filter health=unhealthy" in cmd:
                return ["app1-web-1", "db-1"]
            if "--filter status=exited" in cmd:
                return ["app1-worker-1"]

            if cmd.startswith(
                "container inspect --type container -f '{{ index .Config.Labels \"com.docker.compose.project\" }}'"
            ):
                container = cmd.split()[-1]
                if container in ("app1-web-1", "app1-worker-1"):
                    return ["app1"]
                if container == "db-1":
                    return ["db"]
                return [""]

            if cmd.startswith(
                "container inspect --type container -f '{{ index .Config.Labels \"com.docker.compose.project.working_dir\" }}'"
            ):
                container = cmd.split()[-1]
                if container in ("app1-web-1", "app1-worker-1"):
                    return ["/BASE/app1"]
                if container == "db-1":
                    return ["/BASE/db"]
                return [""]

            if "compose" in cmd:
                return []

            return []

        def fake_isfile(path):
            return path in (
                "/BASE/app1/compose.yml",
                "/BASE/db/compose.yml",
            )

        old_print_bash = s.print_bash
        old_isfile2 = s.os.path.isfile
        try:
            s.print_bash = fake_print_bash
            s.os.path.isfile = fake_isfile

            errors = s.main(
                "/BASE",
                manipulation_services=[],
                timeout=None,
                state_file=".app-control-state",
            )

            self.assertEqual(errors, 0)

            restart_cmds = [c for c in cmd_log if "compose" in c and " restart" in c]
            self.assertTrue(
                any(
                    'compose --chdir "/BASE/app1" --project "app1" restart' in c
                    for c in restart_cmds
                )
            )
            self.assertTrue(
                any(
                    'compose --chdir "/BASE/db" --project "db" restart' in c
                    for c in restart_cmds
                )
            )

            self.assertTrue(
                all("--project" in c for c in restart_cmds),
                "Wrapper calls must include --project",
            )
        finally:
            s.print_bash = old_print_bash
            s.os.path.isfile = old_isfile2

    def test_a_label_carrying_shell_syntax_never_reaches_compose(self):
        s = self.script
        labels = {
            "evil-project-1": ('x"$(touch /tmp/pwned)"', "/BASE/app1"),
            "evil-workdir-1": ("app1", '/BASE/app1" ; touch /tmp/pwned ; "'),
        }
        cmd_log = []

        def fake_print_bash(cmd):
            cmd_log.append(cmd)
            if "--filter health=unhealthy" in cmd:
                return list(labels)
            if "--filter status=exited" in cmd:
                return []
            container = cmd.split()[-1]
            if "com.docker.compose.project.working_dir" in cmd:
                return [labels[container][1]]
            if "com.docker.compose.project" in cmd:
                return [labels[container][0]]
            return []

        old_print_bash = s.print_bash
        old_isfile = s.os.path.isfile
        try:
            s.print_bash = fake_print_bash
            s.os.path.isfile = lambda *_args, **_kwargs: True

            errors = s.main(
                "/BASE",
                manipulation_services=[],
                timeout=None,
                state_file=".app-control-state",
            )
        finally:
            s.print_bash = old_print_bash
            s.os.path.isfile = old_isfile

        self.assertEqual(errors, 1)
        self.assertEqual([c for c in cmd_log if c.startswith("compose ")], [])
        self.assertFalse(any("pwned" in c for c in cmd_log if "inspect" not in c))

    def test_a_project_paused_by_app_control_is_not_restarted(self):
        s = self.script
        cmd_log = []
        with tempfile.TemporaryDirectory() as base:
            project = Path(base) / "app1"
            project.mkdir()
            (project / "compose.yml").write_text("services: {}\n")
            (project / ".app-control-state").write_text("stopped\n")

            def fake_print_bash(cmd):
                cmd_log.append(cmd)
                if "health=unhealthy" in cmd:
                    return []
                if "status=exited" in cmd:
                    return ["app1-web-1\tExited (1) 2 minutes ago"]
                if "com.docker.compose.project.working_dir" in cmd:
                    return [str(project)]
                if "com.docker.compose.project" in cmd:
                    return ["app1"]
                return []

            old_print_bash = s.print_bash
            try:
                s.print_bash = fake_print_bash
                errors = s.main(
                    base,
                    manipulation_services=[],
                    timeout=None,
                    state_file=".app-control-state",
                )
            finally:
                s.print_bash = old_print_bash

        self.assertEqual(errors, 0)
        self.assertFalse([c for c in cmd_log if c.startswith("compose ")])

    def test_a_container_without_labels_is_never_described_in_full(self):
        cmd_log = []

        def fake_print_bash(cmd):
            cmd_log.append(cmd)
            return []

        with (
            unittest.mock.patch.object(self.script, "print_bash", fake_print_bash),
            self.assertRaises(RuntimeError),
        ):
            self.script.get_compose_project_info("app1-web-1")

        self.assertTrue(cmd_log)
        self.assertEqual([c for c in cmd_log if ".Config.Labels" not in c], [])

    def repair(self, base: Path, *workdirs: str) -> tuple[int, int]:
        """
        Args:
            base: the base directory handed to the script.
            workdirs: the working directory label of each failed container.

        Returns:
            The exit code of the script and the number of its compose commands.
        """
        cmd_log = []
        labels = {f"web-{number}": label for number, label in enumerate(workdirs)}

        def fake_print_bash(cmd):
            cmd_log.append(cmd)
            if cmd.startswith("container ps"):
                return list(labels) if "health=unhealthy" in cmd else []
            if "com.docker.compose.project.working_dir" in cmd:
                return [labels[cmd.split()[-1]]]
            if "container inspect" in cmd:
                return ["app1"]
            return []

        with (
            unittest.mock.patch.object(self.script, "print_bash", fake_print_bash),
            unittest.mock.patch.object(self.script, "log_kill"),
        ):
            code = self.script.main(
                str(base),
                manipulation_services=[],
                timeout=None,
                state_file=".app-control-state",
            )
        return code, len([c for c in cmd_log if c.startswith("compose ")])

    def test_only_a_project_below_the_base_directory_is_restarted(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root) / "compose"
            other = Path(root) / "compose-other"
            nested = base / "app1" / "workspaces" / "team"
            for directory in (nested, other):
                directory.mkdir(parents=True)
            for directory in (base, base / "app1", nested, other):
                (directory / "compose.yml").write_text("services: {}\n")
            (base / "linked").symlink_to(other)

            for workdir in (base / "app1", nested):
                with self.subTest(workdir=workdir):
                    self.assertEqual(self.repair(base, str(workdir)), (0, 1))
            for workdir in (
                str(base),
                str(other),
                f"{base}/../compose-other",
                str(base / "linked"),
            ):
                with self.subTest(workdir=workdir):
                    self.assertEqual(self.repair(base, workdir), (0, 0))

    def test_a_working_directory_in_a_symlink_loop_does_not_stop_the_next_repair(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            (base / "app1").mkdir()
            (base / "app1" / "compose.yml").write_text("services: {}\n")
            (base / "loop").symlink_to(base / "loop")
            self.assertEqual(
                self.repair(base, str(base / "loop"), str(base / "app1")), (1, 1)
            )


class TestCommandStatus(unittest.TestCase):
    def test_a_command_killed_by_a_signal_is_a_failure(self):
        script = load_script_module()
        killed = mock.Mock(returncode=-9)
        killed.communicate.return_value = (b"", b"")

        with (
            mock.patch.object(script.subprocess, "Popen", return_value=killed),
            self.assertRaises(RuntimeError),
        ):
            script.bash("compose restart")


class TestSwarmTask(unittest.TestCase):
    def _repair(self, labels):
        """
        Args:
            labels: the labels of the one container that exited with an error.

        Returns:
            The exit code of a repair on that node, and the compose commands
            it ran.
        """
        script = load_script_module()
        cmd_log = []

        def fake_print_bash(cmd):
            cmd_log.append(cmd)
            if cmd.startswith("container ps"):
                listed = set(re.findall(r"label=(\S+)", cmd)) <= set(labels)
                if "status=exited" in cmd and listed:
                    return ["app1_web.1.x2c\tExited (137) 12 minutes ago"]
                return []
            if cmd.startswith("container inspect"):
                return [
                    labels.get(key, "") for key in re.findall(r'Labels "(\S+)"', cmd)
                ]
            return []

        with (
            mock.patch.object(script, "print_bash", fake_print_bash),
            mock.patch.object(
                script.os.path, "isfile", lambda path: path == "/BASE/app1/compose.yml"
            ),
        ):
            code = script.main(
                "/BASE",
                manipulation_services=[],
                timeout=None,
                state_file=".app-control-state",
            )
        return code, [cmd for cmd in cmd_log if cmd.startswith("compose ")]

    def test_a_dead_task_of_an_image_compose_built_is_left_to_the_swarm(self):
        code, commands = self._repair({"com.docker.compose.project": "app1"})

        self.assertEqual(code, 0)
        self.assertEqual(commands, [])

    def test_a_dead_container_compose_started_is_restarted(self):
        code, commands = self._repair(
            {
                "com.docker.compose.project": "app1",
                "com.docker.compose.project.working_dir": "/BASE/app1",
            }
        )

        self.assertEqual(code, 0)
        self.assertEqual(
            commands, ['compose --chdir "/BASE/app1" --project "app1" restart']
        )


class TestPortConflict(unittest.TestCase):
    COMPOSE = 'compose --chdir "/BASE/app1" --project "app1"'

    def _repair(self, swarm_state):
        """
        Args:
            swarm_state: the swarm state the engine reports for the node.

        Returns:
            The exit code of a repair that meets a port conflict, and the
            commands it ran beside the ones that only read.
        """
        script = load_script_module()
        cmd_log = []

        def fake_print_bash(cmd):
            cmd_log.append(cmd)
            if "health=unhealthy" in cmd:
                return ["app1-web-1"]
            if "com.docker.compose.project.working_dir" in cmd:
                return ["/BASE/app1"]
            if cmd.startswith("container inspect"):
                return ["app1"]
            if "LocalNodeState" in cmd:
                return [swarm_state]
            if cmd == f"{self.COMPOSE} restart":
                raise RuntimeError("Bind for :::80 failed: port is already allocated")
            return []

        with (
            mock.patch.object(script, "print_bash", fake_print_bash),
            mock.patch.object(
                script.os.path, "isfile", lambda path: path == "/BASE/app1/compose.yml"
            ),
        ):
            code = script.main(
                "/BASE",
                manipulation_services=[],
                timeout=None,
                state_file=".app-control-state",
            )
        return code, [cmd for cmd in cmd_log if not cmd.startswith("container ")]

    def test_a_swarm_node_keeps_its_docker_daemon_and_reports_the_conflict(self):
        for swarm_state in ("active", "locked"):
            with self.subTest(swarm_state=swarm_state):
                code, commands = self._repair(swarm_state)

                self.assertEqual(code, 1)
                self.assertEqual(commands, [f"{self.COMPOSE} restart"])

    def test_a_node_outside_a_swarm_recreates_the_project_on_a_fresh_daemon(self):
        code, commands = self._repair("inactive")

        self.assertEqual(code, 0)
        self.assertEqual(
            commands,
            [
                f"{self.COMPOSE} restart",
                f"{self.COMPOSE} down",
                "systemctl restart docker",
                f"{self.COMPOSE} up -d",
            ],
        )


if __name__ == "__main__":
    unittest.main()
