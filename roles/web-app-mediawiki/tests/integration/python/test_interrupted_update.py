# covers: roles/web-app-mediawiki/files/shell/refresh_extensions.sh roles/web-app-mediawiki/tasks/utils/* roles/web-app-mediawiki/vars/main.yml
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ansible.plugins.filter.core import path_join
from ansible.plugins.test.core import changed
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-mediawiki"
IMAGE = "mediawiki_custom"
OLD = "1.46.2"
NEW = "1.47.0"


class TestInterruptedUpdate(unittest.TestCase):
    in_pod = False

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.volume = self.root / "pod/extensions"
        self.volume.mkdir(parents=True)
        bundled = self.root / "html/extensions/VisualEditor"
        bundled.mkdir(parents=True)
        (bundled / "extension.json").write_text("{}")
        self.environment = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False, default=False),
        )
        self.environment.filters["path_join"] = path_join
        self.environment.tests["changed"] = changed
        declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        self.variables = {
            name: declared[name]
            for name in declared
            if name.startswith("MEDIAWIKI_EXTENSIONS_") and "_MARKER" in name
        } | {
            "IS_KUBERNETES_MODE": self.in_pod,
            "MEDIAWIKI_BUNDLED_DIR": str(self.root / "html"),
            "MEDIAWIKI_CUSTOM_IMAGE_REF": IMAGE,
            "MEDIAWIKI_EXTENSIONS_SEED_MOUNT": str(self.volume),
            "MEDIAWIKI_HTML_DIR": str(self.root / ("pod" if self.in_pod else "html")),
            "MEDIAWIKI_LOCAL_CID": IMAGE,
            "MEDIAWIKI_USER": "www-data",
            "MEDIAWIKI_VOLUME_EXTENSIONS": "extensions",
        }
        for name in (
            "MEDIAWIKI_EXTENSIONS_MOUNT",
            "MEDIAWIKI_REFRESH_COMMAND",
            "MEDIAWIKI_RECORD_COMMAND",
        ):
            self.variables[name] = self._value(declared[name])

    def _value(self, template: str) -> Any:
        """
        Args:
            template: a template that is one expression.

        Returns:
            Its value, with the type it has.
        """
        expression = template.strip().removeprefix("{{").removesuffix("}}")
        return self.environment.compile_expression(expression)(**self.variables)

    def _in_image(
        self, task: dict, version: str, stdin: str
    ) -> subprocess.CompletedProcess[str]:
        """Run the program a container of the image would run.

        Args:
            task: the Ansible task with the ``container`` command.
            version: what the image sets as ``MEDIAWIKI_VERSION``.
            stdin: what the program reads.
        """
        argv = self._value(task["ansible.builtin.command"]["argv"])
        program = argv[argv.index(IMAGE) + 1 :]
        if not self.in_pod:
            program.insert(0, argv[argv.index("--entrypoint") + 1])
        return subprocess.run(
            program,
            input=stdin,
            capture_output=True,
            text=True,
            check=True,
            env={"PATH": os.environ["PATH"], "MEDIAWIKI_VERSION": version},
        )

    def _deploy(self, version: str, update_fails: bool) -> bool:
        """Run the stack-host steps around the update of the database.

        Args:
            version: the MediaWiki version of the image.
            update_fails: whether ``update.php`` ends with an error.

        Returns:
            Whether the deploy ran ``update.php``.
        """
        refresh = load_yaml_any(str(ROLE / "tasks/utils/refresh_extensions.yml"))[0]
        script = read_text(str(ROLE / "files/shell/refresh_extensions.sh"))
        stdout = self._in_image(refresh, version, script).stdout
        result = {
            "stdout": stdout,
            "changed": self.environment.compile_expression(refresh["changed_when"])(
                mediawiki_extensions_refresh=SimpleNamespace(stdout=stdout)
            ),
        }
        steps = load_yaml_any(str(ROLE / "tasks/utils/stack_host.yml"))
        update = next(
            step
            for step in steps
            if "03_install.yml" in str(step.get("include_tasks", ""))
        )
        unchanged = {"changed": False}
        runs = self.environment.compile_expression(update["when"])(
            mediawiki_extensions_refresh=result,
            _role_templates_render=unchanged,
            _install_results=unchanged,
            _ext_composer=unchanged,
            _vendor=unchanged,
        )
        if runs and update_fails:
            return True
        for step in steps[steps.index(update) + 1 :]:
            if (
                "ansible.builtin.command" in step
                and self.environment.compile_expression(step["when"])(
                    mediawiki_extensions_refresh=result
                )
            ):
                self._in_image(step, version, "")
        return bool(runs)

    def test_an_update_that_failed_runs_again_on_the_next_deploy(self) -> None:
        self._deploy(OLD, update_fails=False)
        self._deploy(NEW, update_fails=True)

        self.assertTrue(
            self._deploy(NEW, update_fails=False),
            "the deploy ends green with the code of the new release on the tables "
            "of the old one",
        )

    def test_a_finished_update_does_not_run_again(self) -> None:
        self._deploy(NEW, update_fails=False)

        self.assertFalse(self._deploy(NEW, update_fails=False))

    def test_a_new_version_updates_after_a_finished_one(self) -> None:
        self._deploy(OLD, update_fails=False)

        self.assertTrue(self._deploy(NEW, update_fails=False))
        self.assertFalse(self._deploy(NEW, update_fails=False))


class TestInterruptedUpdateInThePod(TestInterruptedUpdate):
    in_pod = True


if __name__ == "__main__":
    unittest.main()
