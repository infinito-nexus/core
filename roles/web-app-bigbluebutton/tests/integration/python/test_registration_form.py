from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "roles.web-app-bigbluebutton.tests.unit.python.test_registration_form"
)
SCRIPT = _unit.SCRIPT
SITE_SETTING_STUB = """
Setting = Struct.new(:value) do
  def update!(value:)
    self.value = value
    File.write(ENV.fetch("WRITES"), value)
  end
end

class SiteSetting
  REGISTRATION_METHODS = { open: "open", invite: "invite", approval: "approval" }.freeze

  def self.joins(*)
    self
  end

  def self.find_by!(**)
    @setting ||= Setting.new(ENV.fetch("STORED"))
  end
end

load ARGV.fetch(0)
"""


def _run_script(mode: str, stored: str, wanted: str) -> tuple[int, str, str | None]:
    with tempfile.TemporaryDirectory() as scratch:
        writes = Path(scratch) / "writes"
        completed = subprocess.run(
            ["ruby", "-e", SITE_SETTING_STUB, str(SCRIPT)],
            env={
                **os.environ,
                "MODE": mode,
                "REGISTRATION_METHOD": wanted,
                "STORED": stored,
                "WRITES": str(writes),
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        written = (
            writes.read_text()  # nocheck: cache-read tempdir
            if writes.exists()
            else None
        )
    return completed.returncode, completed.stdout, written


@unittest.skipUnless(shutil.which("ruby"), "needs a ruby interpreter")
class TestRegistrationMethodScript(unittest.TestCase):
    def test_read_reports_the_stored_method_and_writes_nothing(self) -> None:
        status, stdout, written = _run_script("read", "invite", "open")
        self.assertEqual(0, status)
        self.assertEqual(
            {"registration_method": "invite", "pending": True},
            json.loads(stdout.splitlines()[-1]),
        )
        self.assertIsNone(written)

    def test_read_reports_nothing_pending_once_converged(self) -> None:
        _, stdout, written = _run_script("read", "open", "open")
        self.assertFalse(json.loads(stdout.splitlines()[-1])["pending"])
        self.assertIsNone(written)

    def test_converge_writes_only_a_differing_method(self) -> None:
        _, stdout, written = _run_script("converge", "invite", "open")
        self.assertIn("CHANGED RegistrationMethod=open", stdout)
        self.assertEqual("open", written)
        _, stdout, written = _run_script("converge", "open", "open")
        self.assertIn("NOOP RegistrationMethod=open", stdout)
        self.assertIsNone(written)

    def test_an_unknown_mode_fails_before_any_write(self) -> None:
        status, _, written = _run_script("apply", "invite", "open")
        self.assertNotEqual(0, status)
        self.assertIsNone(written)


if __name__ == "__main__":
    unittest.main()
