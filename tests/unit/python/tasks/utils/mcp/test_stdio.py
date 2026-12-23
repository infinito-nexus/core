# covers: group_vars/** plugins/** tasks/utils/mcp/stdio.yml utils/**
from __future__ import annotations

import json
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.templating.ansible import _trust_as_template

STDIO = PROJECT_ROOT / "tasks" / "utils" / "mcp" / "stdio.yml"
NAME = "clubcraft"
ARGV = ["/usr/local/bin/clubcraft", "mcp"]
EDITOR = "codium"


def _tasks():
    for task in load_yaml_str(read_text(str(STDIO))):
        yield task
        yield from task.get("block", [])


def _task(fragment):
    return next(task for task in _tasks() if fragment in task["name"])


def _render(template, **variables):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(template))


def _holds(condition, **variables):
    return _render("{{ (" + condition + ") | bool }}", **variables)


def _argv(fragment, **variables):
    argv = _task(fragment)["ansible.builtin.command"]["argv"]
    values = {"mcp_stdio_name": NAME, "mcp_stdio_argv": ARGV, **variables}
    if isinstance(argv, str):
        return _render(argv, **values)
    return [_render(item, **values) for item in argv]


def _codex_list(*names):
    return {"stdout": json.dumps([{"name": name} for name in names])}


class TestClientGates(unittest.TestCase):
    def test_every_client_block_follows_its_own_flag(self):
        gates = {
            "into Claude": "mcp_stdio_claude | bool",
            "into Codex": "mcp_stdio_codex | bool",
            "into the editor": "mcp_stdio_code | bool",
        }
        for fragment, gate in gates.items():
            with self.subTest(block=fragment):
                self.assertEqual(_task(fragment)["when"], gate)


class TestClaudeRegistration(unittest.TestCase):
    def test_claude_spawns_the_whole_argv_at_user_scope(self):
        self.assertEqual(
            _argv("server with Claude"),
            ["claude", "mcp", "add", "--scope", "user", NAME, "--", *ARGV],
        )

    def test_claude_add_is_skipped_when_claude_already_lists_the_server(self):
        when = _task("server with Claude")["when"]
        listed = {"stdout": f"{NAME}: {' '.join(ARGV)} - Connected"}
        self.assertFalse(
            _holds(when, mcp_stdio_name=NAME, mcp_stdio_claude_list=listed)
        )
        self.assertTrue(
            _holds(when, mcp_stdio_name=NAME, mcp_stdio_claude_list={"stdout": ""})
        )


class TestCodexRegistration(unittest.TestCase):
    def test_codex_spawns_the_whole_argv(self):
        self.assertEqual(
            _argv("server with Codex"), ["codex", "mcp", "add", NAME, "--", *ARGV]
        )

    def test_codex_add_is_skipped_when_codex_already_carries_the_server(self):
        when = _task("server with Codex")["when"]
        listed = _codex_list("github", NAME)
        self.assertFalse(_holds(when, mcp_stdio_name=NAME, mcp_stdio_codex_list=listed))

    def test_codex_add_runs_when_only_a_similar_name_is_listed(self):
        when = _task("server with Codex")["when"]
        listed = _codex_list(f"{NAME}-docs")
        self.assertTrue(_holds(when, mcp_stdio_name=NAME, mcp_stdio_codex_list=listed))


class TestEditorRegistration(unittest.TestCase):
    def test_editor_entry_splits_the_argv_into_command_and_args(self):
        binary, flag, entry = _argv(
            "server with the editor", mcp_stdio_code_binary=EDITOR
        )
        self.assertEqual((binary, flag), (EDITOR, "--add-mcp"))
        self.assertEqual(
            json.loads(entry),
            {"name": NAME, "command": ARGV[0], "args": ARGV[1:]},
        )

    def test_a_server_without_arguments_gets_an_empty_args_list(self):
        entry = _argv(
            "server with the editor",
            mcp_stdio_argv=ARGV[:1],
            mcp_stdio_code_binary=EDITOR,
        )[-1]
        self.assertEqual(json.loads(entry)["args"], [])

    def test_editor_add_runs_only_where_the_binary_was_found(self):
        when = _task("server with the editor")["when"]
        self.assertTrue(_holds(when, mcp_stdio_code_lookup={"rc": 0}))
        self.assertFalse(_holds(when, mcp_stdio_code_lookup={"rc": 1}))


if __name__ == "__main__":
    unittest.main()
