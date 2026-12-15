from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-discourse.test_chat_integration"
)
MATRIX = _unit.MATRIX
MATTERMOST = _unit.MATTERMOST
PLUGIN = _unit.PLUGIN
ROLE = _unit.ROLE
TASKS = _unit.TASKS
_settings = _unit._settings

STUBS = """
require 'json'

class SiteSetting
  def self.values
    @values ||= JSON.parse(File.read(ENV.fetch('STUB_STORE')))
  end

  def self.method_missing(name, *args)
    key = name.to_s.delete_suffix('=')
    return super unless values.key?(key)
    return values[key] unless name.to_s.end_with?('=')

    values[key] = args.first
    File.write(ENV.fetch('STUB_STORE'), JSON.generate(values)) unless ENV.fetch('STUB_DROP_WRITES') == 'true'
  end

  def self.refresh!
    @values = nil
  end

  def self.respond_to_missing?(name, include_private = false)
    values.key?(name.to_s.delete_suffix('=')) || super
  end
end

eval($stdin.read, TOPLEVEL_BINDING, 'stdin')
"""


def _task(module: str, position: int = 0) -> dict:
    """Return one task of the addon task file by its module.

    Args:
        module: fully qualified module key, e.g. ``ansible.builtin.command``
        position: index among the tasks that use ``module``

    Returns:
        the task mapping as Ansible loads it
    """
    return [task for task in load_yaml_any(str(TASKS)) if module in task][position]


def _render(template: str, **variables: object) -> object:
    """Render a templated task value to its native type, as Ansible does.

    Args:
        template: the value with its ``{{ }}`` delimiters, e.g. ``loop``
        variables: the names the template reads

    Returns:
        the native value the template yields
    """
    environment = NativeEnvironment(undefined=StrictUndefined)
    return environment.from_string(template).render(**variables)


def _evaluate(expression: str, **variables: object) -> object:
    """Evaluate a bare Jinja expression such as ``changed_when`` or ``that``.

    Args:
        expression: the expression without ``{{ }}``
        variables: the names the expression reads

    Returns:
        the native value the expression yields
    """
    return _render("{{ " + expression + " }}", **variables)


def _ruby_code(task: dict, settings: list[str]) -> str:
    """Render the code argument a ``rails r`` task passes.

    Args:
        task: a ``container exec … rails r <code>`` task of the addon
        settings: value of ``DISCOURSE_CHAT_INTEGRATION_SETTINGS``

    Returns:
        the Ruby program ``rails r`` evaluates
    """
    argv = task["ansible.builtin.command"]["argv"]
    assert argv[-3:-1] == ["rails", "r"], argv
    environment = Environment(
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    context = {"DISCOURSE_CHAT_INTEGRATION_SETTINGS": settings}

    def lookup(kind: str, relative: str) -> str:
        assert kind == "template", kind
        source = read_text(str(ROLE / "templates" / relative))
        return environment.from_string(source).render(context)

    return environment.from_string(argv[-1]).render(lookup=lookup, **context)


@unittest.skipUnless(shutil.which("ruby"), "needs a ruby interpreter")
class TestChatIntegrationTask(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = Path(self._tmp.name) / "site_settings.json"

    def _seed(self, values: dict[str, bool]) -> None:
        self.store.write_text(json.dumps(values), encoding="utf-8")

    def _stored(self) -> dict[str, bool]:
        text = self.store.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return json.loads(text)

    def _rails_r(
        self, task: dict, settings: list[str], drop_writes: bool = False
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["ruby", "-e", STUBS],
            input=_ruby_code(task, settings),
            capture_output=True,
            text=True,
            env={
                "PATH": os.environ["PATH"],
                "STUB_STORE": str(self.store),
                "STUB_DROP_WRITES": str(drop_writes).lower(),
            },
            check=False,
        )

    def _write(
        self, settings: list[str], drop_writes: bool = False
    ) -> tuple[subprocess.CompletedProcess, bool]:
        task = _task("ansible.builtin.command", 0)
        result = self._rails_r(task, settings, drop_writes)
        changed = _evaluate(
            task["changed_when"],
            **{task["register"]: {"stdout_lines": result.stdout.splitlines()}},
        )
        return result, changed

    def _assertions(
        self, settings: list[str], result: subprocess.CompletedProcess
    ) -> dict[str, bool]:
        readback_task = _task("ansible.builtin.command")
        self.assertEqual(result.returncode, 0, result.stderr)
        assert_task = _task("ansible.builtin.assert")
        loop_var = assert_task["loop_control"]["loop_var"]
        items = _render(
            assert_task["loop"], DISCOURSE_CHAT_INTEGRATION_SETTINGS=settings
        )
        readback = {"stdout_lines": result.stdout.splitlines()}
        return {
            item: all(
                _evaluate(
                    condition,
                    **{loop_var: item, readback_task["register"]: readback},
                )
                for condition in assert_task["ansible.builtin.assert"]["that"]
            )
            for item in items
        }

    def test_a_fresh_instance_is_changed_and_reads_back_enabled(self) -> None:
        self._seed({PLUGIN: False, MATRIX: False, MATTERMOST: False})
        settings = _settings(matrix=True, mattermost=False)

        result, changed = self._write(settings)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(changed, result.stdout)
        self.assertEqual(
            self._assertions(settings, result), {PLUGIN: True, MATRIX: True}
        )

    def test_an_undeployed_partner_keeps_its_provider_setting(self) -> None:
        self._seed({PLUGIN: False, MATRIX: False, MATTERMOST: False})

        result, _ = self._write(_settings(matrix=True, mattermost=False))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self._stored()[MATTERMOST])

    def test_a_converged_instance_reports_no_change(self) -> None:
        seeded = {PLUGIN: True, MATRIX: True, MATTERMOST: False}
        self._seed(seeded)

        result, changed = self._write(_settings(matrix=True, mattermost=False))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(changed, result.stdout)
        self.assertEqual(self._stored(), seeded)

    def test_a_setting_that_does_not_stick_fails_the_assert(self) -> None:
        self._seed({PLUGIN: False, MATRIX: False, MATTERMOST: False})
        settings = _settings(matrix=True, mattermost=False)

        result, _ = self._write(settings, drop_writes=True)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self._assertions(settings, result), {PLUGIN: False, MATRIX: False}
        )

    def test_an_image_without_the_plugin_fails_the_write(self) -> None:
        self._seed({MATRIX: False, MATTERMOST: False})

        result, _ = self._write(_settings(matrix=True, mattermost=False))

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("NoMethodError", result.stderr)


if __name__ == "__main__":
    unittest.main()
