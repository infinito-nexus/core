import tempfile
import types
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from . import PROJECT_ROOT


def load_script_module():
    """
    Import the script under test from roles/svc-ctl-rpr-container-soft/files/python/script.py
    """
    script_path = (
        PROJECT_ROOT
        / "roles"
        / "svc-ctl-rpr-container-soft"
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

            if cmd.startswith(
                "container ps --filter label=com.docker.compose.project --filter health=unhealthy"
            ):
                return ["app1-web-1", "db-1"]
            if cmd.startswith(
                "container ps --filter label=com.docker.compose.project --filter status=exited"
            ):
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
                skip_projects=[],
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
                skip_projects=[],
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
                    skip_projects=[],
                )
            finally:
                s.print_bash = old_print_bash

        self.assertEqual(errors, 0)
        self.assertFalse([c for c in cmd_log if c.startswith("compose ")])

    def test_a_skipped_project_is_not_restarted_while_the_others_are(self):
        s = self.script
        cmd_log = []
        workdirs = {"app1-web-1": "/BASE/app1", "db-1": "/BASE/db"}

        def fake_print_bash(cmd):
            cmd_log.append(cmd)
            if "health=unhealthy" in cmd:
                return list(workdirs)
            if "status=exited" in cmd:
                return []
            container = cmd.split()[-1]
            if "com.docker.compose.project.working_dir" in cmd:
                return [workdirs[container]]
            if "com.docker.compose.project" in cmd:
                return [workdirs[container].rsplit("/", 1)[-1]]
            return []

        old_print_bash = s.print_bash
        old_isfile = s.os.path.isfile
        try:
            s.print_bash = fake_print_bash
            s.os.path.isfile = lambda path: path.endswith("compose.yml")
            errors = s.main(
                "/BASE",
                manipulation_services=[],
                timeout=None,
                state_file=".app-control-state",
                skip_projects=["app1"],
            )
        finally:
            s.print_bash = old_print_bash
            s.os.path.isfile = old_isfile

        restarts = [c for c in cmd_log if c.startswith("compose ")]
        self.assertEqual(errors, 0)
        self.assertFalse([c for c in restarts if '--project "app1"' in c])
        self.assertTrue([c for c in restarts if '--project "db"' in c])

    def test_a_hotplug_project_is_recreated_while_the_others_restart(self):
        s = self.script
        cmd_log = []
        with tempfile.TemporaryDirectory() as base:
            for name in ("robot", "db"):
                (Path(base) / name).mkdir()
                (Path(base) / name / "compose.yml").write_text("services: {}\n")
            (Path(base) / "robot" / "compose.devices.override.yml").write_text(
                "services: {}\n"
            )

            def fake_print_bash(cmd):
                cmd_log.append(cmd)
                if "health=unhealthy" in cmd:
                    return []
                if "status=exited" in cmd:
                    return [
                        "robot-hermes-1\tExited (255) 2 minutes ago",
                        "db-db-1\tExited (1) 2 minutes ago",
                    ]
                project = cmd.split()[-1].split("-", 1)[0]
                if "com.docker.compose.project.working_dir" in cmd:
                    return [f"{base}/{project}"]
                if "com.docker.compose.project" in cmd:
                    return [project]
                return []

            old_print_bash = s.print_bash
            try:
                s.print_bash = fake_print_bash
                errors = s.main(
                    base,
                    manipulation_services=[],
                    timeout=None,
                    state_file=".app-control-state",
                    skip_projects=[],
                )
            finally:
                s.print_bash = old_print_bash

        compose = [c for c in cmd_log if c.startswith("compose ")]
        self.assertEqual(errors, 0)
        self.assertEqual(
            compose,
            [
                (
                    f'compose --chdir "{base}/robot" --project "robot" '
                    "up -d --no-build --force-recreate"
                ),
                f'compose --chdir "{base}/db" --project "db" restart',
            ],
        )


if __name__ == "__main__":
    unittest.main()
