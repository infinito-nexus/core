import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

ROLE = PROJECT_ROOT / "roles" / "dsk-mcp-remote"
HARNESSES = {
    "claude": "dsk-gnt-claude",
    "codex": "dsk-gnt-codex",
    "cursor": "dsk-gnt-cursor",
    "pi": "dsk-gnt-pi",
}


def _yaml(relative):
    return load_yaml_str(read_text(str(ROLE / relative)))


def _task(fragment):
    return next(
        task for task in _yaml("tasks/00_core.yml") if fragment in task.get("name", "")
    )


def _render(template, **variables):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(template))


class RenderTaskTests(unittest.TestCase):
    def setUp(self):
        self.task = _task("Render the remote MCP servers")

    def test_bearers_travel_on_stdin_not_argv(self):
        command = self.task["ansible.builtin.command"]
        self.assertIn("mcp_remote_servers", command["stdin"])
        self.assertNotIn("mcp_remote_servers", " ".join(command["argv"]))

    def test_task_output_is_masked(self):
        self.assertEqual(self.task["no_log"], "{{ MASK_CREDENTIALS_IN_LOGS | bool }}")

    def test_files_are_written_as_the_workstation_user(self):
        self.assertTrue(self.task["become"])
        self.assertEqual(self.task["become_user"], "{{ mcp_remote_user }}")

    def test_change_is_reported_only_when_the_renderer_says_so(self):
        changed_when = "{{ (" + self.task["changed_when"] + ") | bool }}"
        self.assertTrue(
            _render(changed_when, mcp_remote_render={"stdout": "CHANGED\n"})
        )
        self.assertFalse(
            _render(changed_when, mcp_remote_render={"stdout": "UNCHANGED\n"})
        )


class HarnessGateTests(unittest.TestCase):
    def test_each_agent_flag_follows_its_role_on_the_host(self):
        services = _yaml(ROLE_FILE_META_SERVICES)
        for key, role in HARNESSES.items():
            for flag in ("enabled", "shared"):
                with self.subTest(key=key, flag=flag):
                    on = _render(services[key][flag], group_names=[role])
                    off = _render(services[key][flag], group_names=["dsk-mcp-remote"])
                    self.assertEqual((on, off), (True, False))

    def test_each_target_reads_its_agent_flag(self):
        targets = _yaml(ROLE_FILE_VARS_MAIN)["mcp_remote_targets"]
        self.assertEqual(set(targets), set(HARNESSES))
        for key, expression in targets.items():
            with self.subTest(key=key):
                self.assertIn(f"'services.{key}.enabled'", expression)

    def test_server_list_defaults_to_empty(self):
        self.assertEqual(_yaml(ROLE_FILE_META_SERVICES)["mcp-remote"]["servers"], [])


if __name__ == "__main__":
    unittest.main()
