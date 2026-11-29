from __future__ import annotations

import os
import shlex
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from jinja2 import Environment, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles/svc-ai-ollama/tasks/01_manager_ops.yml"
TASK_NAME = "⬇️ Pre-pull Ollama models"
ATTEMPTS = 3
STUB = """#!/bin/sh
count=$(($(cat "$PULL_COUNT") + 1))
echo "$count" >"$PULL_COUNT"
[ "$count" -ge "$PULL_SUCCEEDS_AT" ] && exit 0
echo "Error: pull model manifest: 503: upstream connect error" >&2
exit 1
"""


def _rendered_pull() -> str:
    for task in load_yaml_any(str(TASKS)):
        if task.get("name") == TASK_NAME:
            environment = Environment(
                autoescape=select_autoescape(default_for_string=False)
            )
            environment.filters["quote"] = shlex.quote
            return environment.from_string(task["ansible.builtin.shell"]).render(
                OLLAMA_PRELOAD_ATTEMPTS=ATTEMPTS,
                OLLAMA_PRELOAD_RETRY_DELAY=0,
                OLLAMA_LOCAL_CID="ollama-cid",
                model={"alias": "llama3.2:1b"},
            )
    raise AssertionError(f"task {TASK_NAME!r} not found in {TASKS}")


def _pull(succeeds_at: int) -> tuple[int, int]:
    """Args:
    succeeds_at: the pull call that first succeeds; every earlier one fails
        like a registry 503.

    Returns:
        The exit code of the rendered pull and the number of pull calls.
    """
    with TemporaryDirectory() as directory:
        root = Path(directory)
        stub = root / "container"
        stub.write_text(STUB, encoding="utf-8")
        stub.chmod(0o755)
        counter = root / "count"
        counter.write_text("0", encoding="utf-8")
        result = subprocess.run(
            ["sh", "-c", _rendered_pull()],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
            env={
                **os.environ,
                "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "PULL_COUNT": str(counter),
                "PULL_SUCCEEDS_AT": str(succeeds_at),
            },
        )
        calls = int(
            counter.read_text(
                encoding="utf-8"
            )  # nocheck: cache-read -- the stub rewrites it in this flow
        )
    return result.returncode, calls


class TestPreloadRetry(unittest.TestCase):
    def test_a_transient_registry_error_is_retried_inside_the_async_job(self):
        self.assertEqual(_pull(succeeds_at=ATTEMPTS), (0, ATTEMPTS))

    def test_a_pull_that_succeeds_at_once_runs_once(self):
        self.assertEqual(_pull(succeeds_at=1), (0, 1))

    def test_a_registry_that_never_answers_fails_after_the_last_attempt(self):
        self.assertEqual(_pull(succeeds_at=ATTEMPTS + 1), (1, ATTEMPTS))


if __name__ == "__main__":
    unittest.main()
