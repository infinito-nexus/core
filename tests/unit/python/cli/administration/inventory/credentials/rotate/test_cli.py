from __future__ import annotations

import contextlib
import fcntl
import io
import json
import os
import shlex
import shutil
import unittest
import unittest.mock
from pathlib import Path

from cli.administration.inventory.credentials.rotate import cli

from ._fixture import APP, OLD_VALUES, FixtureProject

MODULE = "cli.administration.inventory.credentials.rotate"


class _Base:
    hook = False
    file_secret = False
    swarm = False

    def setUp(self):
        self.project = FixtureProject(
            hook=self.hook, file_secret=self.file_secret, swarm=self.swarm
        )
        self.addCleanup(self.project.cleanup)
        self.runs: list[list[str]] = []
        self.exit_codes: list[int] = []
        patches = (
            unittest.mock.patch(
                f"{MODULE}.cli.detect_project_root", return_value=self.project.root
            ),
            unittest.mock.patch(f"{MODULE}.apply.run", side_effect=self._run),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def _run(self, action, _cwd):
        self.runs.append(action.argv)
        return self.exit_codes.pop(0) if self.exit_codes else 0

    def main(self, step: str, name: str = "api_secret", answers=("y",) * 10, extra=()):
        replies = iter(answers)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cli.main(
                [
                    "--inventory-dir",
                    str(self.project.inventory),
                    "--role",
                    APP,
                    "--step",
                    step,
                    "--name",
                    name,
                    *extra,
                ],
                ask=lambda _question: next(replies),
            )
        return code, output.getvalue()

    def backups(self) -> list:
        return sorted(self.project.host_vars.parent.glob("*.backup"))


class TestStart(_Base, unittest.TestCase):
    def test_start_rotates_redeploys_and_verifies(self):
        code, _ = self.main("start")
        self.assertEqual(code, 0)
        self.assertNotEqual(
            self.project.plaintext("api_secret"), OLD_VALUES["api_secret"]
        )
        self.assertEqual(len(self.runs), 2)

    def test_no_value_reaches_the_output_or_a_command(self):
        _, output = self.main("start")
        new = self.project.plaintext("api_secret")
        exposed = output + "".join(" ".join(argv) for argv in self.runs)
        for value in (new, OLD_VALUES["api_secret"]):
            self.assertNotIn(value, exposed)

    def test_declining_changes_nothing(self):
        before = self.project.inventory_bytes()
        code, _ = self.main("start", answers=("n",))
        self.assertEqual(code, 1)
        self.assertEqual(self.project.inventory_bytes(), before)
        self.assertEqual(self.backups(), [])

    def test_a_refusal_leaves_no_safety_copy(self):
        code, _ = self.main("start", name="seal_key")
        self.assertEqual(code, 1)
        self.assertEqual(self.backups(), [])

    def test_the_printed_undo_restores_the_inventory(self):
        before = self.project.inventory_bytes()
        self.exit_codes = [2]
        code, output = self.main("start")
        self.assertEqual(code, 1)
        copy_line = next(
            line.strip()
            for line in output.splitlines()
            if line.strip().startswith("cp ")
        )
        _, source, destination = shlex.split(copy_line)
        shutil.copyfile(source, destination)
        self.assertEqual(self.project.inventory_bytes(), before)

    def test_a_start_after_a_failed_redeploy_resumes_without_a_new_value(self):
        self.exit_codes = [2]
        self.main("start")
        rotated = self.project.plaintext("api_secret")
        backups = self.backups()
        self.runs.clear()
        code, _ = self.main("start")
        self.assertEqual(code, 0)
        self.assertEqual(self.project.plaintext("api_secret"), rotated)
        self.assertEqual(self.backups(), backups)
        self.assertEqual(
            [
                json.loads(argv[argv.index("-e") + 1])["sync_scope"]
                for argv in self.runs
            ],
            ["role", "probe"],
        )

    def test_the_new_value_reaches_no_stream_inside_github_actions(self):
        stderr = io.StringIO()
        with (
            unittest.mock.patch.dict("os.environ", {"GITHUB_ACTIONS": "true"}),
            unittest.mock.patch("sys.__stderr__", stderr),
            contextlib.redirect_stderr(stderr),
        ):
            code, output = self.main("start")
        self.assertEqual(code, 0)
        leaked = self.project.plaintext("api_secret") in output + stderr.getvalue()
        self.assertFalse(leaked, "the generated value reached stdout or stderr")

    def test_the_inventory_is_locked_from_read_to_write(self):
        held: list[bool] = []
        real_start = cli.state.start

        def start(*args, **kwargs):
            descriptor = os.open(self.project.host_vars.parent, os.O_RDONLY)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.append(False)
            except BlockingIOError:
                held.append(True)
            finally:
                os.close(descriptor)
            real_start(*args, **kwargs)

        with unittest.mock.patch(f"{MODULE}.cli.state.start", side_effect=start):
            self.main("start")
        self.assertEqual(held, [True])

    def test_an_inventory_file_outside_the_directory_is_refused(self):
        before = self.project.inventory_bytes()
        outside = self.project.root / "elsewhere" / "devices.yml"
        outside.parent.mkdir()
        outside.write_text("all: {}\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.main("start", extra=("--inventory-file", str(outside)))
        self.assertEqual(self.project.inventory_bytes(), before)
        self.assertEqual((self.runs, self.backups()), ([], []))

    def test_an_emergency_never_offers_to_restore_the_leaked_value(self):
        self.exit_codes = [2]
        code, output = self.main("start", extra=("--emergency",))
        self.assertEqual(code, 1)
        restores = [
            line for line in output.splitlines() if line.strip().startswith("cp ")
        ]
        self.assertEqual(restores, [])

    def test_a_start_after_a_failed_emergency_resumes_without_a_new_value(self):
        self.exit_codes = [2]
        self.main("start", extra=("--emergency",))
        rotated = self.project.plaintext("api_secret")
        code, _ = self.main("start")
        self.assertEqual(code, 0)
        self.assertEqual(self.project.plaintext("api_secret"), rotated)

    def test_a_declined_redeploy_fails_a_later_verify(self):
        self.main("start", answers=("y", "n"))
        code, _ = self.main("verify")
        self.assertEqual(code, 1)

    def test_an_emergency_names_the_safety_copy_to_delete(self):
        _, output = self.main("start", extra=("--emergency",))
        removal = next(
            line.strip()
            for line in output.splitlines()
            if line.strip().startswith("rm ")
        )
        self.assertEqual(
            [Path(shlex.split(removal)[1]).resolve()],
            [path.resolve() for path in self.backups()],
        )


class TestComplete(_Base, unittest.TestCase):
    def test_complete_inside_the_window_changes_nothing(self):
        self.main("start")
        after_start = self.project.inventory_bytes()
        code, _ = self.main("complete")
        self.assertEqual(code, 1)
        self.assertEqual(self.project.inventory_bytes(), after_start)

    def test_a_complete_whose_rollout_stopped_resumes(self):
        self.main("start")
        code, _ = self.main("complete", answers=("y", "n"), extra=("--emergency",))
        self.assertEqual(code, 1)
        self.runs.clear()
        code, _ = self.main("complete")
        self.assertEqual(code, 0)
        self.assertEqual(
            [
                json.loads(argv[argv.index("-e") + 1])["sync_scope"]
                for argv in self.runs
            ],
            ["role", "probe"],
        )
        self.assertNotIn(
            "api_secret_previous",
            self.project.document()["applications"][APP]["secrets"]["credentials"],
        )


class TestVerify(_Base, unittest.TestCase):
    def test_a_standalone_verify_offers_no_rollback(self):
        self.main("start")
        self.main("complete", extra=("--emergency",))
        code, output = self.main("verify", answers=("n",))
        self.assertEqual(code, 1)
        restores = [
            line for line in output.splitlines() if line.strip().startswith("cp ")
        ]
        self.assertEqual(restores, [])


class TestHook(_Base, unittest.TestCase):
    hook = True

    def test_start_runs_the_hook_after_the_redeploy_and_for_verify(self):
        code, _ = self.main("start")
        self.assertEqual(code, 0)
        steps = [
            (extra["sync_scope"], extra.get("rotation_step"))
            for extra in (json.loads(argv[argv.index("-e") + 1]) for argv in self.runs)
        ]
        self.assertEqual(steps, [("role", None), ("task", "start"), ("task", "verify")])


class TestFileMountedSecretInCompose(_Base, unittest.TestCase):
    file_secret = True

    def test_the_generic_probe_carries_the_rotation(self):
        code, _ = self.main("start")
        self.assertEqual(code, 0)
        scopes = [
            json.loads(argv[argv.index("-e") + 1])["sync_scope"] for argv in self.runs
        ]
        self.assertEqual(scopes, ["role", "probe"])


class TestFileMountedSecretInSwarm(_Base, unittest.TestCase):
    file_secret = True
    swarm = True

    def test_every_step_refuses_before_touching_anything(self):
        before = self.project.inventory_bytes()
        for step in ("start", "verify", "complete"):
            with self.subTest(step=step):
                code, _ = self.main(step)
                self.assertEqual(code, 1)
        self.assertEqual(self.project.inventory_bytes(), before)
        self.assertEqual((self.runs, self.backups()), ([], []))


class TestFileMountedSecretInSwarmWithHook(_Base, unittest.TestCase):
    file_secret = True
    swarm = True
    hook = True

    def test_the_hook_lets_the_rotation_run(self):
        code, _ = self.main("start")
        self.assertEqual(code, 0)
        self.assertNotEqual(
            self.project.plaintext("api_secret"), OLD_VALUES["api_secret"]
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
