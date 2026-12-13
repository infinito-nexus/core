from __future__ import annotations

import importlib
import unittest

from tests.utils import image_slice

_unit = importlib.import_module("tests.unit.python.utils.install.lint.test_main")
_BAKE = _unit._BAKE
_TOOLCHAIN_STAGE = _unit._TOOLCHAIN_STAGE

_SYSTEM_STEP = "INFINITO_(PYTHON|DOCKER_CLI|PACKAGE|INTERPRETERS)_INSTALL_SCRIPT="


def _bake_indexes(runs: list[str]) -> list[int]:
    return [index for index, run in enumerate(runs) if _BAKE.search(run)]


class TestImageBake(unittest.TestCase):
    def test_the_bake_follows_the_system_step_and_skips_a_host_runner(  # nocheck: test.text-presence -- checks the Dockerfile RUN steps parsed by image_slice.stage_runs
        self,
    ) -> None:
        runs = image_slice.stage_runs(_TOOLCHAIN_STAGE)
        bakes = _bake_indexes(runs)
        self.assertEqual(len(bakes), 1, "the toolchain stage must bake once")
        self.assertIn(
            _SYSTEM_STEP,
            runs[bakes[0] - 1],
            "the bake must run right after the toolchain stage's system "
            "package step, so it resolves packages in the order a runtime "
            "install does",
        )


if __name__ == "__main__":
    unittest.main()
