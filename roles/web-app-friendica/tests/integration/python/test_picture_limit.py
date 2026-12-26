# covers: roles/web-app-friendica/tasks/05_picture_limit.yml roles/web-app-friendica/files/shell/seed_picture_limit.sh roles/web-app-friendica/vars/main.yml plugins/filter/** utils/**

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-friendica"
SCRIPT = ROLE / "files/shell/seed_picture_limit.sh"

CONTAINER = """#!/bin/sh
printf '%s ' "$@" >arguments
cat >script
cat answer
"""

FORM_VALUES_LOOKUP = """from ansible.plugins.lookup import LookupBase

FORMS = [("web-app-friendica", "site")]


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        FORMS.index(tuple(terms))
        return [{"maximagesize": variables["declared_limit"]}]
"""


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestPictureLimit(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workdir = Path(directory.name)
        (self.workdir / "container").write_text(CONTAINER)
        (self.workdir / "container").chmod(0o755)
        (self.workdir / "lookup").mkdir()
        (self.workdir / "lookup/form_values.py").write_text(FORM_VALUES_LOOKUP)

    def _deploy(self, *, declared: str, answer: str) -> tuple[bool, int]:
        """
        Args:
            declared: the limit the inventory declares.
            answer: what the container prints when the script ran in it.

        Returns:
            Whether the play succeeded and how many tasks changed.

        Raises:
            RuntimeError: when the play ends without a recap.
        """
        play = {
            "hosts": "localhost",
            "gather_facts": False,
            "vars_files": [str(ROLE / ROLE_FILE_VARS_MAIN)],
            "vars": {
                "role_path": str(ROLE),
                "declared_limit": declared,
                "FRIENDICA_HOST_NODE": "localhost",
                "FRIENDICA_LOCAL_CID": "friendica-container",
            },
            "tasks": [{"include_tasks": str(ROLE / "tasks/05_picture_limit.yml")}],
        }
        (self.workdir / "play.yml").write_text(json.dumps([play]))
        (self.workdir / "answer").write_text(answer)
        result = subprocess.run(
            [
                "ansible-playbook",
                *("-i", "localhost,", "-c", "local"),
                *("-e", "FRIENDICA_APPLICATION_DIR=/friendica"),
                "play.yml",
            ],
            cwd=self.workdir,
            env={
                **os.environ,
                "PATH": f"{self.workdir}:{os.environ['PATH']}",
                "ANSIBLE_LOOKUP_PLUGINS": str(self.workdir / "lookup"),
                "ANSIBLE_FILTER_PLUGINS": str(PROJECT_ROOT / "plugins/filter"),
                "PYTHONPATH": str(PROJECT_ROOT),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        recap = re.search(r"changed=(\d+)", result.stdout)
        if recap is None:
            raise RuntimeError(f"no recap\n{result.stdout}\n{result.stderr}")
        return result.returncode == 0, int(recap.group(1))

    def _received(self, name: str) -> str:
        return (self.workdir / name).read_text()  # nocheck: cache-read tempdir

    def test_the_script_gets_the_declared_limit_in_bytes(self) -> None:
        self.assertEqual(
            self._deploy(declared="3M", answer="system.maximagesize <= 3145728\n"),
            (True, 1),
        )
        self.assertRegex(
            self._received("arguments"), r" friendica-container sh -s -- 3145728 $"
        )
        self.assertEqual(
            self._received("script").strip(), read_text(str(SCRIPT)).strip()
        )

    def test_a_deploy_that_keeps_the_limit_reports_no_change(self) -> None:
        self.assertEqual(self._deploy(declared="3M", answer=""), (True, 0))

    def test_a_declared_limit_that_is_no_size_fails_the_deploy(self) -> None:
        self.assertEqual(self._deploy(declared="7 pictures", answer=""), (False, 0))
        self.assertFalse((self.workdir / "script").exists())


if __name__ == "__main__":
    unittest.main()
