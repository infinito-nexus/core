from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import unittest

_unit = importlib.import_module(
    "roles.web-app-gitlab.tests.unit.python.test_forms_general"
)
OBJSTORE = _unit.OBJSTORE
SCRIPT = _unit.SCRIPT
SINK = _unit.SINK

LIVE_TRACE = "ci_job_live_trace_enabled"
LIVE_TRACE_STORED = {
    "password_authentication_enabled_for_web": True,
    "signup_enabled": True,
    LIVE_TRACE: True,
}
LIVE_TRACE_WANTED = {
    "password_authentication_enabled_for_web": True,
    "signup_enabled": False,
}
STUBS = """
require 'json'

UPDATES = []

class StubSettings
  def initialize(values)
    @values = values
  end

  def public_send(key)
    @values.fetch(key.to_s)
  end

  def update!(changes)
    UPDATES << changes
  end
end

module ApplicationSetting
  def self.current_without_cache
    StubSettings.new(JSON.parse(ENV.fetch('STUB_STORED')))
  end
end

at_exit { STDERR.puts(JSON.generate(UPDATES)) }
"""


def _run(
    stored: dict,
    wanted: dict,
    second_factor: str = "false",
    enforced: str = "false",
    objstore: str = "true",
):
    env = {
        "PATH": os.environ["PATH"],
        "STUB_STORED": json.dumps(stored),
        SINK: json.dumps(wanted),
        "GITLAB_LOGIN_2FA": second_factor,
        "GITLAB_LOGIN_2FA_ENFORCED": enforced,
        OBJSTORE: objstore,
    }
    program = STUBS + f"eval(File.read({json.dumps(str(SCRIPT))}), TOPLEVEL_BINDING)\n"
    result = subprocess.run(
        ["ruby", "-e", program],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result, json.loads(result.stderr.strip().splitlines()[-1])


@unittest.skipIf(shutil.which("ruby") is None, "ruby is not installed")
class TestTheRunnerWritesTheGeneralForm(unittest.TestCase):
    def test_only_the_settings_that_differ_are_written(self) -> None:
        result, updates = _run(
            {"password_authentication_enabled_for_web": True, "signup_enabled": False},
            {"password_authentication_enabled_for_web": False, "signup_enabled": False},
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([{"password_authentication_enabled_for_web": False}], updates)
        self.assertIn("[CHANGED]", result.stdout)

    def test_a_store_that_holds_the_form_stays_untouched(self) -> None:
        result, updates = _run(
            {"password_authentication_enabled_for_web": False, "signup_enabled": True},
            {"password_authentication_enabled_for_web": False, "signup_enabled": True},
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([], updates)
        self.assertIn("[UNCHANGED]", result.stdout)

    def test_the_second_factor_still_follows_its_own_switch(self) -> None:
        result, updates = _run(
            {
                "password_authentication_enabled_for_web": True,
                "signup_enabled": False,
                "require_two_factor_authentication": False,
                "two_factor_grace_period": 48,
            },
            {"password_authentication_enabled_for_web": True, "signup_enabled": False},
            second_factor="true",
            enforced="true",
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            [{"require_two_factor_authentication": True, "two_factor_grace_period": 0}],
            updates,
        )


@unittest.skipIf(shutil.which("ruby") is None, "ruby is not installed")
class TestTheWriteStaysValidWithoutObjectStorage(unittest.TestCase):
    def test_incremental_logging_follows_the_object_storage(self) -> None:
        converged = {**LIVE_TRACE_STORED, "signup_enabled": False}
        for objstore, stored, expected in (
            (
                "false",
                LIVE_TRACE_STORED,
                [{"signup_enabled": False, LIVE_TRACE: False}],
            ),
            ("false", converged, [{LIVE_TRACE: False}]),
            ("true", LIVE_TRACE_STORED, [{"signup_enabled": False}]),
            ("false", {**converged, LIVE_TRACE: False}, []),
        ):
            with self.subTest(objstore=objstore, stored=stored):
                result, updates = _run(stored, LIVE_TRACE_WANTED, objstore=objstore)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(expected, updates)


if __name__ == "__main__":
    unittest.main()
