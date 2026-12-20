import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

_unit = importlib.import_module(
    "roles.sys-svc-compose.tests.unit.python.files.test_pull"
)
_load_module = _unit._load_module

BUILD_HANDLERS = (
    "🔨 Build compose",
    "🔨 Build the services queued for a lone recreate",
)
TARGETS = ["web", "worker"]
FAKE_COMPOSE = Path(__file__).parent / "fixtures" / "pull_compose.sh"


def _build_calls(name: str, pull_fails: bool) -> tuple[int, list[str]]:
    """
    Args:
        name: the name of a build handler of sys-svc-compose.
        pull_fails: whether the fake ``compose build --pull`` fails.

    Returns:
        The handler shell's exit code and the ``compose`` calls it made.
    """
    (handler,) = [
        handler
        for handler in load_yaml_any(
            str(PROJECT_ROOT / "roles/sys-svc-compose/handlers/compose.yml")
        )
        if handler["name"] == name
    ]
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(CoreFilters().filters())
    script = env.from_string(handler["ansible.builtin.shell"]).render(
        compose_service_up_targets=TARGETS
    )
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "compose").symlink_to(FAKE_COMPOSE)
        log = Path(tmp) / "compose.log"
        run_env = {
            "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(log),
        }
        if pull_fails:
            run_env["STUB_PULL_FAILS"] = "1"
        result = subprocess.run(
            [handler["args"]["executable"], "-c", script],
            cwd=tmp,
            env=run_env,
            capture_output=True,
            text=True,
            check=False,
        )
        written = log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
    return result.returncode, written.splitlines()


class TestComposePull(unittest.TestCase):
    setUpClass = _unit.TestComposePull.__dict__["setUpClass"]
    setUp = _unit.TestComposePull.setUp

    def test_main_raises_when_pull_fails_and_images_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            chdir = Path(td) / "instance"
            chdir.mkdir(parents=True, exist_ok=True)

            lock_dir = Path(td) / "locks"
            lock_key = "kmiss"

            argv = [
                "pull.py",
                "--chdir",
                str(chdir),
                "--project",
                "p",
                "--compose-files",
                "-f a.yml",
                "--lock-dir",
                str(lock_dir),
                "--lock-key",
                lock_key,
            ]

            base_cmd = ["docker", "compose", "-p", "p", "-f", "a.yml"]

            def fake_run_cmd(
                cmd: list[str], *, cwd: Path, env: dict[str, str]
            ) -> tuple[int, str, str]:
                if cmd[-1] == "pull":
                    return 1, "", "pull failed\n"
                if cmd[-2:] == ["config", "--images"]:
                    return 0, "image:1\n", ""
                if cmd[:3] == ["docker", "image", "inspect"]:
                    return 1, "", "no such image\n"
                return 0, "", ""

            with (
                patch.object(sys, "argv", argv),
                patch.object(self.m, "has_buildable_services", return_value=False),
                patch.object(self.m, "run_cmd", side_effect=fake_run_cmd),
                patch.object(self.m, "base_compose_cmd", return_value=base_cmd),
                self.assertRaises(RuntimeError) as ctx,
            ):
                self.m.main()
            self.assertIn("missing locally", str(ctx.exception))


class TestComposePullStreamed(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load_module(
            "roles/sys-svc-compose/files/python/pull.py", "compose_pull_mod_streamed"
        )

    def test_run_streamed_outlives_a_deadline_while_it_keeps_talking(self) -> None:
        chatty = "import time\nfor step in range(40):\n    print(step, flush=True)\n    time.sleep(0.1)\n"

        with patch.object(self.m, "RUN_SILENCE_SECONDS", 2.0):
            rc, out, _err = self.m.run_streamed(
                [sys.executable, "-I", "-S", "-c", chatty],
                cwd=Path("/"),
                env=dict(os.environ),
            )

        self.assertEqual(rc, 0)
        self.assertEqual(out.split()[-1], "39")

    def test_run_streamed_kills_a_command_that_falls_silent(self) -> None:
        with patch.object(self.m, "RUN_SILENCE_SECONDS", 0.5):
            rc, _out, err = self.m.run_streamed(
                [sys.executable, "-c", "import time; time.sleep(60)"],
                cwd=Path("/"),
                env=dict(os.environ),
            )

        self.assertEqual(rc, self.m.TIMEOUT_RC)
        self.assertIn("said nothing for 0.5s", err)


class TestBuildHandlersSharePullCache(unittest.TestCase):
    def test_build_handlers_build_with_pull_and_fall_back_like_pull_py(self) -> None:
        for name in BUILD_HANDLERS:
            with self.subTest(handler=name):
                code, calls = _build_calls(name, pull_fails=True)
                self.assertEqual(code, 0)
                self.assertEqual(len(calls), 2, calls)
                self.assertEqual(calls[0].split()[:2], ["build", "--pull"])
                self.assertEqual(calls[1].split(), ["build", *calls[0].split()[2:]])

    def test_a_successful_pull_build_builds_once(self) -> None:
        for name in BUILD_HANDLERS:
            with self.subTest(handler=name):
                code, calls = _build_calls(name, pull_fails=False)
                self.assertEqual(code, 0)
                self.assertEqual(
                    [call.split()[:2] for call in calls], [["build", "--pull"]]
                )

    def test_the_lone_recreate_builds_only_its_queued_services(self) -> None:
        _, calls = _build_calls(BUILD_HANDLERS[1], pull_fails=True)
        self.assertEqual(
            [call.split() for call in calls],
            [["build", "--pull", *TARGETS], ["build", *TARGETS]],
        )


if __name__ == "__main__":
    unittest.main()
