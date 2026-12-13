import functools
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.annotations.message import in_github_actions

from . import PROJECT_ROOT

SOURCE = PROJECT_ROOT / "roles/dsk-gnt-codex/files/python"
SPEC = importlib.util.spec_from_file_location(
    "validate_codex", SOURCE / "validate_codex.py"
)
validator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(validator)


def needs_codex(test):
    """Skip a test without the Codex CLI on PATH, but fail it in GitHub Actions.

    Args:
        test: test method that drives the real client.
    """

    @functools.wraps(test)
    def guarded(self):
        if shutil.which("codex") is None:
            if in_github_actions():
                self.fail(
                    "needs the Codex CLI, which `make install-codex` puts on PATH "
                    "before `make test` in CI"
                )
            self.skipTest("needs the Codex CLI")
        return test(self)

    return guarded


class NeedsCodexTests(unittest.TestCase):
    def _run(self, codex, actions):
        ran = []

        class Probe(unittest.TestCase):
            @needs_codex
            def test_probe(self):
                ran.append(True)

        result = unittest.TestResult()
        with (
            patch.object(shutil, "which", return_value=codex),
            patch.dict(os.environ),
        ):
            os.environ.pop("GITHUB_ACTIONS", None)
            if actions:
                os.environ["GITHUB_ACTIONS"] = actions
            Probe("test_probe").run(result)
        return result, ran

    def test_a_missing_client_fails_in_github_actions(self):
        result, ran = self._run(None, "true")
        self.assertEqual((len(result.failures), len(result.skipped), ran), (1, 0, []))

    def test_a_missing_client_skips_outside_github_actions(self):
        result, ran = self._run(None, "")
        self.assertEqual((len(result.failures), len(result.skipped), ran), (0, 1, []))

    def test_a_present_client_runs_in_github_actions(self):
        result, ran = self._run("/usr/bin/codex", "true")
        self.assertEqual(
            (result.wasSuccessful(), len(result.skipped), ran), (True, 0, [True])
        )


class ValidationTests(unittest.TestCase):
    def test_rejected_native_config_fails_before_request(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            home = Path(directory)
            manager_spec = importlib.util.spec_from_file_location(
                "manager_fixture", SOURCE / "codex_mode.py"
            )
            manager = importlib.util.module_from_spec(manager_spec)
            manager_spec.loader.exec_module(manager)
            payload = {
                "gateway_url": "http://localhost/v1",
                "gateway_key": "fixture",
                "model": "local",
                "initial_mode": "gateway",
                "reasoning_effort": "medium",
                "subscription_model": "",
                "context_tokens": 0,
                "auto_compact_tokens": 0,
                "editor_data_dir": "",
                "helper_path": str(SOURCE / "codex_mode.py"),
                "credential_timeout_ms": 5000,
            }
            manager.configure(home, payload)
            with (
                patch.object(
                    validator.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess([], 1),
                ),
                patch.object(validator.urllib.request, "urlopen") as request,
            ):
                with self.assertRaises(ValueError):
                    validator.validate(SOURCE / "codex_mode.py", home, 20)
                request.assert_not_called()
