# covers: ansible.cfg meta/categories.yml meta/distros.yml
from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from cli.meta.ci.custom_roles import command
from cli.meta.ci.custom_roles.declaration import prepare
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml_str
from utils.roles.custom import CustomRoleError

URL = "https://github.com/acme-private/landing-role.git"
TAG = "v7.3.1-hidden"
SECRET = dump_yaml_str(
    {
        "applications": {
            "web-app-cst-landing": {
                "custom": True,
                "source": {
                    "url": URL,
                    "version": TAG,
                    "path": "roles/web-app-cst-landing",
                },
            }
        }
    }
)
HIDDEN = (URL, TAG, "acme-private", "landing-role", "roles/web-app-cst-landing")
MASK_COMMAND = "::add-mask::"
RUNNER_UNESCAPES = (("%0D", "\r"), ("%0A", "\n"), ("%25", "%"))


def runner_view(out: str) -> tuple[set[str], str]:
    """
    Args:
        out: what a step printed.

    Returns:
        The values the runner registers as masks, unescaped in the runner's
        order, and the lines it shows as log text.
    """
    registered: set[str] = set()
    visible: list[str] = []
    for line in out.splitlines():
        if not line.startswith(MASK_COMMAND):
            visible.append(line)
            continue
        data = line.removeprefix(MASK_COMMAND)
        for escaped, raw in RUNNER_UNESCAPES:
            data = data.replace(escaped, raw)
        registered.add(data)
    return registered, "\n".join(visible)


class CommandFixture:
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.roles = self.base / "roles"
        self.roles.mkdir()
        self.output = self.base / "github_output"
        self.output.touch()

    def run_prepare(self, secret: str) -> tuple[int, str, str]:
        env = {
            command.DECLARATION_ENV: secret,
            "GITHUB_OUTPUT": str(self.output),
            "GITHUB_REPOSITORY_OWNER": "infinito-nexus",
        }
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            code = command.run_prepare(self.base / "inv", self.roles, env)
        return code, out.getvalue(), err.getvalue()


class TestPrepare(CommandFixture, unittest.TestCase):
    def test_masks_every_source_value_before_printing_role_names(self):
        code, out, err = self.run_prepare(SECRET)
        self.assertEqual(0, code, err)
        lines = out.splitlines()
        masked = {
            line.removeprefix("::add-mask::")
            for line in lines
            if line.startswith("::add-mask::")
        }
        self.assertLessEqual({URL, TAG, "acme-private", "landing-role"}, masked)
        visible = "\n".join(
            line for line in lines if not line.startswith("::add-mask::")
        )
        for hidden in HIDDEN:
            self.assertNotIn(hidden, visible + err)
        self.assertIn("web-app-cst-landing", visible)
        outputs = dict(
            line.split("=", 1) for line in read_text(str(self.output)).splitlines()
        )
        self.assertEqual("acme-private", outputs["owner"])
        self.assertEqual("landing-role", outputs["repositories"])
        self.assertEqual("web-app-cst-landing", outputs["roles"])
        self.assertTrue(Path(outputs["inventory"]).is_file())

    def test_the_runner_masks_a_multi_line_or_percent_source_whole(self):
        version = "v7%0Ahidden"
        path = "hidden-dir\nnested/web-app-cst-landing"
        secret = dump_yaml_str(
            {
                "applications": {
                    "web-app-cst-landing": {
                        "custom": True,
                        "source": {"url": URL, "version": version, "path": path},
                    }
                }
            }
        )
        code, out, err = self.run_prepare(secret)
        self.assertEqual(0, code, err)
        registered, visible = runner_view(out)
        self.assertLessEqual(
            {version, path, "hidden-dir", "nested/web-app-cst-landing"}, registered
        )
        for hidden in ("hidden-dir", "nested", "hidden"):
            self.assertNotIn(hidden, visible)

    def test_a_refused_declaration_masks_nothing_and_writes_nothing(self):
        refused = SECRET.replace("custom: true", "custom: false")
        code, out, err = self.run_prepare(refused)
        self.assertEqual(1, code)
        for hidden in HIDDEN:
            self.assertNotIn(hidden, out + err)
        self.assertEqual("", read_text(str(self.output)))
        self.assertFalse((self.base / "inv").exists())

    def test_missing_secret_fails_without_outputs(self):
        code, _out, _err = self.run_prepare("")
        self.assertEqual(1, code)
        self.assertEqual("", read_text(str(self.output)))


class TestPull(CommandFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.inventory = prepare(
            SECRET, self.base / "inv", self.roles, "infinito-nexus"
        ).inventory

    def run_pull(self) -> tuple[int, str]:
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            code = command.run_pull(self.inventory, self.roles, self.base / "work")
        return code, out.getvalue() + err.getvalue()

    def test_placed_roles_are_reported_by_name_only(self):
        lines = [
            f"web-app-cst-landing: {URL} roles/web-app-cst-landing @ {TAG} (commit {'c' * 40})",
            "web-app-cst-old: removed, the inventory no longer declares it",
        ]
        with unittest.mock.patch.object(command, "pull", return_value=lines) as pull:
            code, shown = self.run_pull()
        self.assertEqual(0, code)
        pull.assert_called_once_with(self.inventory, self.roles, self.base / "work")
        self.assertIn("custom role web-app-cst-landing: placed", shown)
        self.assertIn("custom role web-app-cst-old: not declared by this run", shown)
        for hidden in (*HIDDEN, "c" * 40):
            self.assertNotIn(hidden, shown)

    def test_a_refused_pull_names_the_role_but_never_the_source(self):
        error = CustomRoleError(
            f"web-app-cst-landing: git fetch of {TAG} failed: fatal: repository "
            f"'{URL}/' not found"
        )
        with unittest.mock.patch.object(command, "pull", side_effect=error):
            code, shown = self.run_pull()
        self.assertEqual(1, code)
        self.assertIn("web-app-cst-landing", shown)
        for hidden in HIDDEN:
            self.assertNotIn(hidden, shown)


if __name__ == "__main__":
    unittest.main()
