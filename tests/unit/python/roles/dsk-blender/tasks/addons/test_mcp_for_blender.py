import json
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_VARS_MAIN,
)
from utils.templating.ansible import _trust_as_template

ROLE = PROJECT_ROOT / "roles/dsk-blender"
ADDONS = "/home/alice/.config/blender/5.2/scripts/addons"
FLATPAK_APP = "org.blender.Blender"
FLATPAK_ADDONS = f"/home/alice/.var/app/{FLATPAK_APP}/config/blender/5.2/scripts/addons"


def _yaml(relative):
    return load_yaml_str(read_text(str(ROLE / relative)))


def _tasks():
    for task in _yaml("tasks/addons/mcp-for-blender.yml"):
        yield task
        yield from task.get("block", [])


def _task(fragment):
    return next(task for task in _tasks() if fragment in task["name"])


def _render(template, **variables):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(template))


def _holds(condition, **variables):
    return _render("{{ (" + condition + ") | bool }}", **variables)


def _codex_list(*names):
    return {"stdout": json.dumps([{"name": name} for name in names])}


class TestAddonActivation(unittest.TestCase):
    def test_addons_dir_is_the_path_the_role_script_prints(self):
        resolved = _render(
            _yaml(ROLE_FILE_VARS_MAIN)["blender_mcp_addons_dir"],
            blender_addons_dir={"stdout": ADDONS},
        )
        self.assertEqual(resolved, ADDONS)

    def test_enable_reports_change_only_when_it_saved_the_preferences(self):
        changed_when = _task("Enable the Blender MCP add-on")["changed_when"]
        result = {"stdout": "BlenderMCP addon registered\nADDON=present\n"}
        self.assertFalse(_holds(changed_when, blender_mcp_addon_enable=result))
        result = {"stdout": "ADDON=enabled\n"}
        self.assertTrue(_holds(changed_when, blender_mcp_addon_enable=result))


class TestFlatpakSandboxGate(unittest.TestCase):
    def _var(self, name, **variables):
        return _render(_yaml(ROLE_FILE_VARS_MAIN)[name], **variables)

    def _startable(self, app, sandbox):
        return self._var(
            "blender_mcp_blender_startable",
            blender_mcp_flatpak_app=app,
            blender_mcp_flatpak_sandbox=sandbox,
        )

    def test_a_flathub_addons_dir_names_its_app(self):
        app = self._var(
            "blender_mcp_flatpak_app", blender_mcp_addons_dir=FLATPAK_ADDONS
        )
        self.assertEqual(app, FLATPAK_APP)

    def test_a_distribution_addons_dir_names_no_app(self):
        app = self._var("blender_mcp_flatpak_app", blender_mcp_addons_dir=ADDONS)
        self.assertEqual(app, "")

    def test_a_refused_flatpak_sandbox_makes_blender_unstartable(self):
        self.assertFalse(self._startable(FLATPAK_APP, {"rc": 1}))

    def test_a_flatpak_sandbox_that_starts_keeps_blender_startable(self):
        self.assertTrue(self._startable(FLATPAK_APP, {"rc": 0}))

    def test_a_distribution_blender_is_startable_without_the_probe(self):
        self.assertTrue(self._startable("", {"skipped": True}))

    def test_a_refused_sandbox_is_reported_not_skipped_silently(self):
        report = _task("Flatpak sandbox refused to start")
        self.assertIn("ansible.builtin.debug", report)
        self.assertEqual(report["when"], "not (blender_mcp_blender_startable | bool)")
        message = _render(
            report["ansible.builtin.debug"]["msg"],
            blender_mcp_flatpak_app=FLATPAK_APP,
            blender_mcp_flatpak_sandbox={
                "rc": 1,
                "stderr": "bwrap: Creating new namespace failed: Permission denied\n",
            },
            blender_mcp_addons_dir=FLATPAK_ADDONS,
        )
        self.assertIn("bwrap: Creating new namespace failed", message)
        self.assertIn("not enabled", message)


class TestCodexRegistration(unittest.TestCase):
    def test_codex_service_follows_the_codex_role(self):
        codex = _yaml(ROLE_FILE_META_SERVICES)["codex"]
        for flag in ("enabled", "shared"):
            on = _render(codex[flag], group_names=["dsk-blender", "dsk-gnt-codex"])
            off = _render(codex[flag], group_names=["dsk-blender", "dsk-gnt-claude"])
            self.assertEqual((on, off), (True, False), flag)

    def test_codex_add_is_skipped_when_codex_already_carries_the_server(self):
        when = _task("Register the Blender MCP server with Codex")["when"]
        listed = _codex_list("github", "blender")
        self.assertFalse(
            _holds(
                when, blender_mcp_server_name="blender", blender_mcp_codex_list=listed
            )
        )

    def test_codex_add_runs_when_only_a_similar_name_is_listed(self):
        when = _task("Register the Blender MCP server with Codex")["when"]
        listed = _codex_list("blender-docs")
        self.assertTrue(
            _holds(
                when, blender_mcp_server_name="blender", blender_mcp_codex_list=listed
            )
        )


if __name__ == "__main__":
    unittest.main()
