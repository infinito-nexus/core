from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-zammad.test_forms_security"
)
SCRIPT = _unit.SCRIPT
SINK = _unit.SINK
WANTED = _unit.WANTED

STUBS = """
require 'json'

WRITES = []

module UserInfo
  def self.current_user_id=(id); end
end

module Setting
  def self.set(name, value)
    WRITES << [name, value]
  end
end

module Role
  def self.where(**)
    self
  end

  def self.pluck(*)
    [2, 1]
  end
end

at_exit { STDERR.puts(JSON.generate(WRITES)) }
"""


def _run(wanted: dict):
    env = {
        "PATH": os.environ["PATH"],
        SINK: json.dumps(wanted),
        "LOGIN_2FA": "true",
        "LOGIN_2FA_ENFORCED": "false",
    }
    program = STUBS + f"eval(File.read({json.dumps(str(SCRIPT))}), TOPLEVEL_BINDING)\n"
    result = subprocess.run(
        ["ruby", "-e", program], env=env, capture_output=True, text=True, check=False
    )
    return result, json.loads(result.stderr.strip().splitlines()[-1])


@unittest.skipIf(shutil.which("ruby") is None, "ruby is not installed")
class TestTheScriptWritesTheSecurityForm(unittest.TestCase):
    def test_every_sink_field_is_set_before_the_second_factor(self) -> None:
        result, writes = _run(WANTED)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([[name, value] for name, value in WANTED.items()], writes[:3])
        self.assertEqual(
            ["two_factor_authentication_method_authenticator_app", True], writes[3]
        )


if __name__ == "__main__":
    unittest.main()
