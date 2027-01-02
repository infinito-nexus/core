# covers: .github/workflows/call-test.yml meta/test_parts.yml scripts/tests/code/run.sh utils/tests/parts.py
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.utils.ci.workflow.step import environment, steps_running
from tests.utils.code_runner import RUN_SCRIPT, fill_checkout
from tests.utils.pytest_files import MARK
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.tests.parts import FILE_META_TEST_PARTS

SUITE = "integration"
LINKED = ("meta", "pyproject.toml", "roles", "tests", "utils")


def legs() -> list[str]:
    """
    Returns:
        The ``test_part`` that every CI leg of the integration suite hands
        to ``make``.
    """
    workflow = load_yaml_any(str(PROJECT_ROOT / ".github/workflows/call-test.yml"))
    job = workflow["jobs"]["test"]
    [step] = steps_running(job, "make test targets=")
    return [
        environment({"matrix": leg}, step)["test_part"]
        for leg in job["strategy"]["matrix"]["include"]
        if leg["targets"] == f"test-{SUITE}"
    ]


def collected(part: str) -> Counter[str]:
    """
    Args:
        part: the ``test_part`` the runner gets, empty for the whole suite.

    Returns:
        How often pytest would load each test file when the runner starts it.
    """
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        fill_checkout(root)
        for name in LINKED:
            (root / name).symlink_to(PROJECT_ROOT / name)
        proc = subprocess.run(
            ["bash", RUN_SCRIPT],
            cwd=root,
            env={
                "HOME": str(root),
                "INFINITO_RUNNING_ON_ACT": "false",
                "INFINITO_RUNNING_ON_GITHUB": "true",
                "INFINITO_TEST_LEDGER": "false",
                "INFINITO_TEST_LEDGER_DIR": str(root),
                "INFINITO_TEST_PATTERN": "test*.py",
                "INFINITO_TEST_TYPE": SUITE,  # nocheck: makefile-supplied
                "INFINITO_WORKER_CPU": "1",
                "PATH": f"{root / 'bin'}:{os.environ['PATH']}",
                "PYTEST_ADDOPTS": "--collect-only -s -p tests.utils.pytest_files",
                "PYTHON": sys.executable,
                "test_part": part,
            },
            capture_output=True,
            text=True,
            check=False,
        )
    found = Counter(
        line.removeprefix(MARK)
        for line in proc.stdout.splitlines()
        if line.startswith(MARK)
    )
    if not found:
        raise AssertionError(proc.stdout + proc.stderr)
    return found


class TestPartsOfTheIntegrationSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with ThreadPoolExecutor() as pool:
            cls.whole, *cls.parts = pool.map(collected, ["", *legs()])

    def test_the_parts_hold_every_file_of_the_suite_once(self) -> None:
        self.assertGreater(len(self.parts), 1)
        together = sum(self.parts, Counter())
        self.assertEqual(set(self.whole.values()), {1})
        self.assertEqual(together, self.whole)
        for index in range(len(self.parts)):
            with self.subTest(lost=index + 1):
                rest = self.parts[:index] + self.parts[index + 1 :]
                self.assertNotEqual(sum(rest, Counter()), self.whole)

    def test_the_slow_files_named_exist(self) -> None:
        slow = load_yaml_any(str(PROJECT_ROOT / FILE_META_TEST_PARTS))[SUITE]["files"]
        self.assertEqual(sorted(set(slow) - set(self.whole)), [])


if __name__ == "__main__":
    unittest.main()
