from __future__ import annotations

import json
import re
import shlex
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-gitlab"
TASKS = ROLE / "tasks" / "utils" / "platform_admin.yml"

ROOT_SECRET = "stub-root secret $x"
ADMIN_SECRET = "stub-admin 'secret' \\n"
SECRET_READS = re.compile(r"IFS= read -r (\w+)")


def _shell_task() -> dict:
    """Return the runner task, the one shell task of ``platform_admin.yml``."""
    return next(
        task for task in load_yaml_any(str(TASKS)) if "ansible.builtin.shell" in task
    )


def _runner_task(design_enabled: bool, design_files: list[dict]) -> tuple[str, str]:
    """Render the runner task's command and stdin with Ansible's block trimming.

    Args:
        design_enabled: value of ``GITLAB_DESIGN_ENABLED``
        design_files: ``gitlab_design_files.results`` of the slurp loop

    Returns:
        the shell command and the stdin (one line per secret the host shell
        reads, then the Ruby program ``rails runner -`` evaluates)
    """
    task = _shell_task()
    environment = Environment(
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["bool"] = bool
    environment.filters["to_json"] = json.dumps
    environment.filters["quote"] = shlex.quote

    def lookup(kind: str, relative: str) -> str:
        assert kind == "file", kind
        return read_text(str(ROLE / "files" / relative)).rstrip()

    values = {
        "lookup": lookup,
        "GITLAB_DESIGN_ENABLED": design_enabled,
        "gitlab_design_files": {"results": design_files},
        "GITLAB_RAILS_LOCAL_CID": "stub-cid",
        "GITLAB_RAILS_BIN": "gitlab-rails",
        "GITLAB_INIT_ROOT_PASSWORD": ROOT_SECRET,
        "GITLAB_ADMIN_PASSWORD": ADMIN_SECRET,
    }
    shell = task["ansible.builtin.shell"]
    command = environment.from_string(shell["cmd"]).render(**values)
    stdin = environment.from_string(shell["stdin"]).render(**values) + "\n"
    return command, stdin


class TestRunnerSecrets(unittest.TestCase):
    def test_the_passwords_reach_the_host_shell_on_stdin_in_read_order(self) -> None:
        task = _shell_task()
        cmd = task["ansible.builtin.shell"]["cmd"]
        _, stdin = _runner_task(False, [])

        self.assertEqual(
            SECRET_READS.findall(cmd.split("container exec")[0]),
            ["GITLAB_ROOT_PASSWORD", "GITLAB_ADMIN_PASSWORD"],
        )
        self.assertEqual(stdin.split("\n")[:2], [ROOT_SECRET, ADMIN_SECRET])
        self.assertFalse(
            {"GITLAB_ROOT_PASSWORD", "GITLAB_ADMIN_PASSWORD"} & set(task["environment"])
        )

    def test_the_passwords_stay_off_the_rendered_command(self) -> None:
        command, _ = _runner_task(False, [])

        self.assertNotIn(ROOT_SECRET, command)
        self.assertNotIn(ADMIN_SECRET, command)

    def test_every_read_is_checked_for_an_empty_value_before_the_exec(self) -> None:
        host = _shell_task()["ansible.builtin.shell"]["cmd"].split("container exec")[0]
        for read in SECRET_READS.finditer(host):
            self.assertIn(f'"${{{read.group(1)}:?', host[read.end() :], read.group(1))


if __name__ == "__main__":
    unittest.main()
