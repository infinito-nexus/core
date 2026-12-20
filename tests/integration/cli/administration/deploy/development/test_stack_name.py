from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from cli.administration.deploy.development.stack import normalize
from utils.cache.files import PROJECT_ROOT

ROOT = Path(PROJECT_ROOT)
SHOWN = (
    "INFINITO_DISTRO",
    "INFINITO_CONTAINER",
    "INFINITO_RUNNER_PREFIX",
    "INFINITO_STACK_NAME",
)
FIXTURES = Path(__file__).parent / "fixtures"


def scratch_dir(test: unittest.TestCase) -> Path:
    path = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, path)
    return path


def clean_env(**overrides: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("INFINITO_", "COMPOSE_"))
        and k not in ("BASH_ENV", "PYTHONPATH", "VENV", "PYTHON", "VIRTUAL_ENV")
    }
    env["PYTHONPATH"] = str(ROOT)
    env.update(overrides)
    return env


class TestShellHelper(unittest.TestCase):
    def run_helper(self, **overrides: str) -> list[str]:
        bin_dir = scratch_dir(self)
        (bin_dir / "docker").symlink_to(FIXTURES / "docker.sh")
        env = clean_env(
            PATH=f"{bin_dir}:{os.environ['PATH']}",
            VENV=str(Path(sys.executable).parent.parent),
            **overrides,
        )
        proc = subprocess.run(
            ["bash", str(FIXTURES / "infinito_compose.sh"), "ps", "-q", "infinito"],
            env=env,
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        return proc.stdout.splitlines()

    def test_unnamed_call_passes_the_implicit_project_and_the_files(self):
        argv = self.run_helper()
        self.assertEqual(
            argv[:5], ["compose", "-p", normalize(ROOT.name), "-f", "compose.yml"]
        )
        self.assertEqual(argv[-3:], ["ps", "-q", "infinito"])

    def test_named_call_passes_the_stack_name(self):
        argv = self.run_helper(INFINITO_STACK_NAME="demo")
        self.assertEqual(argv[:3], ["compose", "-p", "demo"])


class TestLoaderContainerNames(unittest.TestCase):
    DOTENV: ClassVar[dict[str, dict[str, str]]] = {
        "main": {
            "INFINITO_DISTRO": "debian",
            "INFINITO_CONTAINER": "infinito_nexus_debian",
            "INFINITO_RUNNER_PREFIX": "infinito",
            "INFINITO_STACK_NAME": "",
        },
        "worktree": {
            "INFINITO_DISTRO": "debian",
            "INFINITO_CONTAINER": "infinito_nexus_feature_iam_reqs_x",
            "INFINITO_RUNNER_PREFIX": "infinito-feature-iam-reqs-x",
            "INFINITO_STACK_NAME": "",
        },
    }

    def load(self, dotenv: dict[str, str], *steps: str) -> dict[str, str]:
        checkout = scratch_dir(self)
        loader = checkout / "scripts" / "meta" / "env"
        loader.mkdir(parents=True)
        for name in ("load.sh", "python.sh"):
            shutil.copy(ROOT / "scripts" / "meta" / "env" / name, loader)
        (checkout / ".env").write_text(
            "".join(f"{k}={v}\n" for k, v in dotenv.items()), encoding="utf-8"
        )
        proc = subprocess.run(
            ["bash", str(FIXTURES / "load_steps.sh"), *steps],
            env=clean_env(SHOWN_KEYS=" ".join(SHOWN)),
            cwd=checkout,
            capture_output=True,
            text=True,
            check=True,
        )
        return dict(line.split("=", 1) for line in proc.stdout.splitlines())

    def test_unnamed_main_checkout_keeps_the_dotenv_names(self):
        self.assertEqual(self.load(self.DOTENV["main"], "load"), self.DOTENV["main"])

    def test_unnamed_worktree_keeps_its_pinned_names(self):
        shown = self.load(self.DOTENV["worktree"], "load", "load")
        self.assertEqual(shown, self.DOTENV["worktree"])

    def test_a_named_stack_derives_its_container_names(self):
        shown = self.load(self.DOTENV["worktree"], "INFINITO_STACK_NAME=demo-1", "load")
        self.assertEqual(shown["INFINITO_CONTAINER"], "infinito_nexus_demo_1")
        self.assertEqual(shown["INFINITO_RUNNER_PREFIX"], "infinito-demo-1")

    def test_naming_a_stack_after_the_first_load_derives_its_names(self):
        shown = self.load(
            self.DOTENV["main"], "load", "INFINITO_STACK_NAME=demo", "load"
        )
        self.assertEqual(shown["INFINITO_CONTAINER"], "infinito_nexus_demo")

    def test_dropping_the_name_restores_the_dotenv_names(self):
        shown = self.load(
            self.DOTENV["worktree"],
            "INFINITO_STACK_NAME=demo",
            "load",
            "INFINITO_STACK_NAME=",
            "load",
        )
        self.assertEqual(shown, self.DOTENV["worktree"])


if __name__ == "__main__":
    unittest.main()
