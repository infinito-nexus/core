from __future__ import annotations

import importlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ._spec_secrets_process import MASKER, VALUE, exec_tool, fakes, install, make_run

unit = importlib.import_module(
    "tests.unit.python.roles.test-e2e-playwright.test_spec_secrets_container"
)
ENV_TRIGGERS = unit.ENV_TRIGGERS
UNCHECKED = unit.UNCHECKED
STAGE_ENV = fakes.STAGE_ENV
TOUCH = fakes.TOUCH


def bad_run(*replacements: tuple[str, str]) -> tuple[int, bool]:
    """Mask a run whose env file sets ``NODE_OPTIONS``, its command a probe.

    Args:
        *replacements: changes to the masker or its container check, for a
            negative control.

    Returns:
        The masker's exit code and whether the probe ran.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        helper = install(root / "bin", root, *replacements)
        directory = make_run(helper, f"LONG_KEY={VALUE}\n")
        marker = root / "ran"
        container, env = exec_tool(
            root, directory, [sys.executable, "-c", TOUCH, str(marker)]
        )
        (root / "stage" / ".env").write_text(
            f"{STAGE_ENV}{ENV_TRIGGERS['node_options']}\n", encoding="utf-8"
        )
        masker = [sys.executable, str(root / "bin" / MASKER.name), "mask"]
        result = subprocess.run(
            [*masker, str(directory), str(root / "reports"), "--", *container, "--"],
            capture_output=True,
            check=False,
            env=env,
        )
        return result.returncode, marker.exists()


class TestSpecSecretsContainer(unittest.TestCase):
    def test_a_refused_container_never_runs(self) -> None:
        self.assertEqual(bad_run(), (70, False))


class TestSpecSecretsContainerNegativeControls(unittest.TestCase):
    def test_a_masker_that_leaves_the_container_part_unchecked_is_caught(
        self,
    ) -> None:
        self.assertEqual(bad_run(UNCHECKED), (0, True))


if __name__ == "__main__":
    unittest.main()
