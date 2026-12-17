# covers: cli/__init__.py cli/administration/__init__.py cli/administration/deploy/__init__.py cli/administration/deploy/development/__init__.py cli/administration/deploy/development/cli.py cli/administration/deploy/development/stack.py cli/administration/deploy/pool/__init__.py cli/administration/deploy/pool/serve/__init__.py cli/administration/deploy/pool/serve/__main__.py
from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path

from utils.runner.loop import CHECKOUT_KEY, IMAGE_KEY, INSTALL_KEY, ROOTS_KEY

SERVE_MODULE = "cli.administration.deploy.pool.serve.__main__"


class TestTheRunnerSettings(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(os.path.realpath(self._tmp.name))
        self.serve = importlib.import_module(SERVE_MODULE)
        self.env = {
            self.serve.QUEUE_KEY: str(self.base / "cache" / "jobs"),
            self.serve.COMPOSE_KEY: "runner-1",
            self.serve.SRC_KEY: str(self.base / "Repositories" / "core"),
            ROOTS_KEY: str(self.base / "Repositories"),
            INSTALL_KEY: str(self.base / "runner" / "1"),
            CHECKOUT_KEY: str(self.base / "runner" / "1" / "checkout"),
            IMAGE_KEY: "infinito/arch:0123abcd",
        }

    def _refusal(self, **changed: str) -> str:
        with self.assertRaises(SystemExit) as raised:
            self.serve.settings({**self.env, **changed})
        return str(raised.exception.code)

    def test_a_runner_copies_its_jobs_into_its_own_directory(self) -> None:
        _queue, runner = self.serve.settings(self.env)
        self.assertEqual(
            [runner.install, runner.checkout],
            [self.base / "runner" / "1", self.base / "runner" / "1" / "checkout"],
        )

    def test_a_runner_without_an_absolute_job_directory_does_not_start(self) -> None:
        for checkout in ("", "checkout", "./checkout"):
            with self.subTest(checkout=checkout):
                self.assertIn(CHECKOUT_KEY, self._refusal(**{CHECKOUT_KEY: checkout}))
        env = dict(self.env)
        del env[CHECKOUT_KEY]
        with self.assertRaises(SystemExit):
            self.serve.settings(env)

    def test_a_runner_without_its_image_does_not_start(self) -> None:
        self.assertIn(IMAGE_KEY, self._refusal(**{IMAGE_KEY: ""}))
        _queue, runner = self.serve.settings(self.env)
        self.assertEqual(runner.image, self.env[IMAGE_KEY])

    def test_a_linked_path_does_not_start(self) -> None:
        (self.base / "real").mkdir()
        (self.base / "link").symlink_to(self.base / "real")
        refusal = self._refusal(**{INSTALL_KEY: str(self.base / "link")})
        self.assertIn("is or lies below a link", refusal)

    def test_overlapping_queue_install_and_roots_do_not_start(self) -> None:
        for key, path in (
            (self.serve.QUEUE_KEY, self.env[ROOTS_KEY] + "/jobs"),
            (INSTALL_KEY, self.env[ROOTS_KEY]),
            (self.serve.QUEUE_KEY, str(self.base / "runner")),
        ):
            with self.subTest(key=key, path=path):
                self.assertIn("overlap", self._refusal(**{key: path}))

    def test_a_loop_checkout_outside_every_root_does_not_start(self) -> None:
        refusal = self._refusal(**{self.serve.SRC_KEY: str(self.base / "elsewhere")})
        self.assertIn("lies outside every worktree root", refusal)

    def test_a_job_folder_outside_the_install_directory_does_not_start(self) -> None:
        refusal = self._refusal(**{CHECKOUT_KEY: str(self.base / "checkout")})
        self.assertIn(f"is no folder of {INSTALL_KEY}", refusal)


if __name__ == "__main__":
    unittest.main()
