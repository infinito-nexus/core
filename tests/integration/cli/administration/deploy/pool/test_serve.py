from __future__ import annotations

import subprocess
import sys
import unittest

from utils import PROJECT_ROOT

SERVE_MODULE = "cli.administration.deploy.pool.serve.__main__"
PROBE = """
import importlib, os, subprocess, sys, tempfile
from pathlib import Path

repo = Path(sys.argv[1])
sys.path.insert(0, str(repo))
before = set(sys.modules)
serve = importlib.import_module(sys.argv[2])
for extra in sys.argv[3:]:
    importlib.import_module(extra)
from utils.runner import jobs, loop


class Stop(Exception):
    pass


def stop(_seconds):
    raise Stop


def run(argv, **_kwargs):
    return subprocess.CompletedProcess(argv, 0)


with tempfile.TemporaryDirectory() as tmp:
    base = Path(os.path.realpath(tmp))
    roots = base / "worktrees"
    (roots / "core" / loop.ENTRY).parent.mkdir(parents=True)
    (roots / "core" / loop.ENTRY).write_text("#!/bin/sh\\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=roots / "core", check=True)
    install = base / "install" / "1"
    install.mkdir(parents=True)
    queue, runner = serve.settings(
        {
            serve.QUEUE_KEY: str(base / "jobs"),
            serve.COMPOSE_KEY: "runner-1",
            serve.SRC_KEY: str(roots / "core"),
            loop.ROOTS_KEY: str(roots),
            loop.INSTALL_KEY: str(install),
            loop.CHECKOUT_KEY: str(install / "checkout"),
            loop.IMAGE_KEY: "toolchain",
        }
    )
    record = jobs.submit(queue, str(roots / "core"), "compose-deploy", [], False, 0.0)
    try:
        loop.serve(queue, runner, run, lambda: 0.0, stop, 0, serve.teardown)
    except Stop:
        pass
    print(jobs.job(queue, record.id).state)
loaded = {name.split(".")[0] for name in set(sys.modules) - before}
foreign = sorted(
    top
    for top in loaded
    if top not in sys.stdlib_module_names and not (repo / top).is_dir()
)
print(" ".join(foreign))
"""


def _probe(*extra: str) -> tuple[str, list[str], str]:
    done = subprocess.run(
        [sys.executable, "-I", "-c", PROBE, str(PROJECT_ROOT), SERVE_MODULE, *extra],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    lines = done.stdout.splitlines()
    state = lines[0] if lines else ""
    foreign = lines[1].split() if len(lines) > 1 else []
    return state, foreign, done.stderr


class TestThePoolLoopRunsOnTheBarePython(unittest.TestCase):
    def test_it_imports_and_runs_a_job_on_the_stdlib_and_the_repo_alone(
        self,
    ) -> None:
        state, foreign, stderr = _probe()
        self.assertEqual(state, "done", stderr)
        self.assertEqual(
            foreign,
            [],
            "the runner image ships python3 without third-party packages; "
            "keep YAML and other third-party reads in host-side modules such "
            "as utils.runner.role",
        )

    def test_a_module_that_needs_pyyaml_on_the_way_is_reported(self) -> None:
        state, foreign, stderr = _probe("utils.cache.yaml")
        self.assertEqual(state, "done", stderr)
        self.assertIn("yaml", foreign)

    def test_the_host_side_role_module_stays_out_of_the_loop(self) -> None:
        _state, foreign, _stderr = _probe("utils.runner.role")
        self.assertIn("yaml", foreign)


if __name__ == "__main__":
    unittest.main()
