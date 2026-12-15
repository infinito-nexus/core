"""The one GitLab ``rails runner`` that realigns root, ensures the platform
administrator and converges the appearance.

The command and stdin of ``tasks/utils/platform_admin.yml`` are rendered the
way Ansible renders them and run under ``sh`` with a stub ``container`` that
evaluates the rest of stdin like ``rails runner -`` does
(``eval($stdin.read, TOPLEVEL_BINDING, "stdin")``) against stub models. Both
passwords reach the steps only through the first two stdin lines. The scripts
end early with ``exit(0)`` and fail with ``abort``; one boot is only
equivalent to three if neither ends the run for the steps behind it.
"""

from __future__ import annotations

import base64
import importlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-gitlab.test_rails_steps"
)
ADMIN_SECRET = _unit.ADMIN_SECRET
ROOT_SECRET = _unit.ROOT_SECRET
_runner_task = _unit._runner_task
_shell_task = _unit._shell_task

CONTAINER_STUB = Path(__file__).parent / "fixtures" / "container.sh"

STUBS = """
require 'json'

class String
  def present?
    !empty?
  end
end

class StubUser
  attr_accessor :password_confirmation, :password_automatically_set
  attr_writer :admin, :password

  def initialize(password, admin)
    @password = password
    @admin = admin
    @password_automatically_set = false
  end

  def valid_password?(candidate)
    candidate == @password
  end

  def password_automatically_set?
    @password_automatically_set
  end

  def admin?
    @admin
  end

  def save!
    true
  end
end

STUB_USERS = JSON.parse(ENV.fetch('STUB_USERS')).transform_values { |password, admin| StubUser.new(password, admin) }

module User
  def self.find_by_username(name)
    STUB_USERS[name]
  end

  def self.find_by_any_email(_email)
    nil
  end
end

class Appearance
  TEXTS = %i[title pwa_name pwa_short_name].freeze
  UPLOADS = %i[logo header_logo favicon pwa_icon].freeze
  Upload = Struct.new(:file)

  attr_writer(*TEXTS, *UPLOADS)

  def self.first
    new
  end

  TEXTS.each { |field| define_method(field) { instance_variable_get("@#{field}").to_s } }
  UPLOADS.each { |field| define_method(field) { Upload.new(nil) } }

  def save!
    true
  end
end

eval($stdin.read, TOPLEVEL_BINDING, 'stdin')
"""


class TestRunnerSecrets(unittest.TestCase):
    def test_the_host_shell_refuses_an_empty_password_line(self) -> None:
        host = _shell_task()["ansible.builtin.shell"]["cmd"].split("container exec")[0]
        for stdin, reached in (
            ("root\nadmin\n", True),
            ("\nadmin\n", False),
            ("root\n\n", False),
        ):
            result = subprocess.run(
                ["sh", "-c", host + "echo REACHED"],
                input=stdin,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual("REACHED" in result.stdout, reached, stdin)


@unittest.skipUnless(shutil.which("ruby"), "needs a ruby interpreter")
class TestRailsSteps(unittest.TestCase):
    def _run(
        self,
        users: dict[str, list],
        title: str = "",
        design_enabled: bool = False,
        design_files: list[dict] | None = None,
    ) -> subprocess.CompletedProcess:
        command, stdin = _runner_task(design_enabled, design_files or [])
        with tempfile.TemporaryDirectory() as bin_dir:
            (Path(bin_dir) / "container").symlink_to(CONTAINER_STUB)
            env = {
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "STUB_RUBY": STUBS,
                "STUB_USERS": json.dumps(users),
                "GITLAB_ROOT_USERNAME": "root",
                "GITLAB_ADMIN_USERNAME": "administrator",
                "GITLAB_ADMIN_EMAIL": "administrator@example.invalid",
                "GITLAB_ADMIN_NAME": "Platform Administrator",
                "GITLAB_ADMIN_SSO_UID": "",
                "GITLAB_DESIGN_TITLE": title,
            }
            return subprocess.run(
                ["sh", "-c", command],
                input=stdin,
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )

    def test_three_unchanged_steps_each_report_and_nothing_changes(self) -> None:
        result = self._run(
            {
                "root": [ROOT_SECRET, True],
                "administrator": [ADMIN_SECRET, True],
            }
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        for label in ("realign_root_password", "ensure_platform_admin", "appearance"):
            self.assertRegex(result.stdout, rf"(?m)^{label}: \[UNCHANGED\] ")
        self.assertNotRegex(result.stdout, r"\[CHANGED\]|\[FAIL\]")

    def test_a_failed_root_realign_still_reports_the_other_steps(self) -> None:
        result = self._run({"administrator": ["drifted", False]})

        self.assertNotEqual(result.returncode, 0)
        self.assertRegex(
            result.stdout,
            r"(?m)^realign_root_password: \[FAIL\] no GitLab user named 'root'$",
        )
        self.assertRegex(
            result.stdout,
            r"(?m)^ensure_platform_admin: \[CHANGED\] administrator: admin, password$",
        )
        self.assertRegex(result.stdout, r"(?m)^appearance: \[UNCHANGED\] ")
        self.assertIn("[FAIL] failed steps: realign_root_password", result.stderr)

    def test_the_uploads_reach_the_appearance_step(self) -> None:
        result = self._run(
            {
                "root": [ROOT_SECRET, True],
                "administrator": [ADMIN_SECRET, True],
            },
            title="Infinito",
            design_enabled=True,
            design_files=[
                {
                    "item": {"field": "logo", "ext": "png", "file": "logo.png"},
                    "content": base64.b64encode(b"logo").decode(),
                },
                {"item": {"field": "favicon", "ext": "ico", "file": "favicon.ico"}},
            ],
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"(?m)^appearance: \[CHANGED\] ")
        self.assertEqual(
            re.findall(r"(?m)^(\w+): \[CHANGED\]", result.stdout), ["appearance"]
        )


if __name__ == "__main__":
    unittest.main()
