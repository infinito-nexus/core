from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "sys-svc-compose"
STUBS = Path(__file__).parent / "fixtures" / "lookup"
APPLICATION = "web-app-probe"
SOURCE = "source.txt"
REVIEWED = "reviewed"
FOREIGN = "foreign"
INVENTORY = {
    "all": {
        "hosts": {
            "probe": {
                "ansible_connection": "local",
                "ansible_become": False,
                "ansible_python_interpreter": sys.executable,
            }
        }
    }
}


class TestRepositoryPinnedCommit(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.work = Path(holder.name)
        self.env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "probe",
            "GIT_AUTHOR_EMAIL": "probe@example.com",
            "GIT_COMMITTER_NAME": "probe",
            "GIT_COMMITTER_EMAIL": "probe@example.com",
        }
        self.origin = self.work / "origin"
        self.origin.mkdir()
        self._git("init", "--quiet", "--initial-branch", "main")
        self.pinned = self._commit(REVIEWED)
        self.foreign = self._commit(FOREIGN)
        self.clone = self.work / "services" / "repository"
        self.built = self.work / "built"
        self.lookups = self.work / "lookup"
        self.lookups.mkdir()
        for name in ("config", "container"):
            shutil.copyfile(STUBS / f"_{name}.py", self.lookups / f"{name}.py")

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.origin,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def _commit(self, content: str) -> str:
        (self.origin / SOURCE).write_text(content)
        self._git("add", SOURCE)
        self._git("commit", "--quiet", "--message", content)
        return self._git("rev-parse", "HEAD")

    def _playbook(self, ref: str, kind: str) -> list[dict[str, Any]]:
        """Args:
            ref: the ref the role passes as ``compose_repository_ref``.
            kind: the ``ref_kind`` its entity declares.

        Returns:
            The play that runs the role's own clone tasks against the origin.
        """
        clone_tasks = str(ROLE / "tasks" / "03_repository.yml")
        touch = {"ansible.builtin.file": {"path": str(self.built), "state": "touch"}}
        return [
            {
                "hosts": "all",
                "gather_facts": False,
                "vars_files": [str(ROLE / ROLE_FILE_VARS_MAIN)],
                "vars": {
                    "application_id": APPLICATION,
                    "compose_repository_url": f"file://{self.origin}",
                    "compose_repository_ref": ref,
                    "compose_repository_dockerfiles": {},
                    "compose_repository_bases": {},
                    "STUB_REF_KIND": kind,
                    "STUB_SERVICES": str(self.clone.parent),
                },
                "tasks": [{"ansible.builtin.include_tasks": clone_tasks}],
                "handlers": [
                    {"name": name, **touch} for name in ("compose-build", "compose-up")
                ],
            }
        ]

    def _ansible_env(self) -> dict[str, str]:
        lookups = (self.lookups, PROJECT_ROOT / "plugins/lookup")
        filters = (PROJECT_ROOT / "plugins/filter", ROLE / "filter_plugins")
        return {
            **self.env,
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_LOOKUP_PLUGINS": os.pathsep.join(map(str, lookups)),
            "ANSIBLE_FILTER_PLUGINS": os.pathsep.join(map(str, filters)),
            "ANSIBLE_LOCAL_TEMP": str(self.work / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(self.work / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
        }

    def _deploy(self, ref: str, kind: str) -> subprocess.CompletedProcess:
        """Args:
            ref: the ref the role passes as ``compose_repository_ref``.
            kind: the ``ref_kind`` its entity declares.

        Returns:
            The run of the role's own clone tasks against the origin.
        """
        playbook = self.work / "playbook.yml"
        dump_yaml(playbook, self._playbook(ref, kind))
        inventory = self.work / "inventory.yml"
        dump_yaml(inventory, INVENTORY)
        return subprocess.run(
            ["ansible-playbook", "-i", str(inventory), str(playbook)],
            cwd=PROJECT_ROOT,
            env=self._ansible_env(),
            capture_output=True,
            text=True,
            check=False,
        )

    def _source(self) -> str:
        return (self.clone / SOURCE).read_text()  # nocheck: cache-read tempdir clone

    def test_the_pinned_commit_is_built(self) -> None:
        run = self._deploy(self.pinned, "commit")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self._source(), REVIEWED)
        self.assertTrue(self.built.exists())

    def test_a_branch_named_like_the_pinned_commit_is_not_built(self) -> None:
        self._git("update-ref", f"refs/heads/{self.pinned}", self.foreign)
        run = self._deploy(self.pinned, "commit")
        self.assertEqual(self._source(), FOREIGN, run.stdout + run.stderr)
        self.assertNotEqual(run.returncode, 0, run.stdout)
        self.assertFalse(self.built.exists())
        message = " ".join(run.stdout.split())
        for part in (APPLICATION, self.pinned, self.foreign):
            with self.subTest(part=part):
                self.assertIn(part, message)

    def test_the_pinned_commit_is_built_without_that_branch_and_clone(self) -> None:
        self._git("update-ref", f"refs/heads/{self.pinned}", self.foreign)
        refused = self._deploy(self.pinned, "commit")
        self.assertIn(f"delete {self.clone}", " ".join(refused.stdout.split()))
        self._git("update-ref", "-d", f"refs/heads/{self.pinned}")
        shutil.rmtree(self.clone)
        run = self._deploy(self.pinned, "commit")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self._source(), REVIEWED)

    def test_a_tag_or_branch_without_a_declared_commit_is_built(self) -> None:
        self._git("tag", "v1.0.0", self.foreign)
        for ref, kind in (("v1.0.0", "tag"), ("main", "branch")):
            with self.subTest(kind=kind):
                run = self._deploy(ref, kind)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertEqual(self._source(), FOREIGN)


if __name__ == "__main__":
    unittest.main()
