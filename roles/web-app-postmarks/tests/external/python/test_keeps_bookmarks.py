# covers: roles/web-app-postmarks/** roles/sys-svc-compose/files/python/compose.py roles/sys-svc-compose/templates/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/**
"""A bookmark inside a real container of Postmarks survives the move to a volume.

External, because the registry of the image has to deliver the real program: only
that one shows where it keeps its data.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

from tests.external.roles.test_e2e_playwright_spec_secrets_masked import BLOCKER, fetch
from tests.integration.infrastructure.kubernetes import _render
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any, load_yaml_str
from utils.modes import COMPOSE
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

ROLE = PROJECT_ROOT / "roles/web-app-postmarks"
KEEP = ROLE / "files/shell/keep_data.sh"
CONTAINER = PROJECT_ROOT / "roles/sys-svc-container/files/python/container.py"
WRAPPER = PROJECT_ROOT / "roles/sys-svc-compose/files/python/compose.py"
FIXTURES = Path(__file__).with_name("fixtures")
SERVICE = "postmarks"
FOLDER = "/app/.data"
OWNER = "999:999"
REFUSED = 3
PULL_SECONDS = 300
SAID = {"role": ROLE, "title": "Bookmarks of Postmarks"}
ONE, TWO = "https://one.example", "https://two.example"


def _docker(*arguments: str, may_fail: bool = False) -> str:
    done = subprocess.run(
        ["docker", *arguments], capture_output=True, text=True, check=False
    )
    if done.returncode and not may_fail:
        raise AssertionError(f"docker {arguments[0]}: {done.stderr}")
    return done.stdout.strip()


class _WithTheEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        service = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))[SERVICE]
        cls.image = f"{service['image']}:{service['version']}"
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.programs = Path(scratch.name)
        (cls.programs / "container").symlink_to(CONTAINER)

    def setUp(self) -> None:
        pull = ["docker", "pull", self.image]
        fetch(self, pull, PULL_SECONDS, self.image, **SAID)
        self.name = f"postmarks-test-{uuid.uuid4().hex[:12]}"
        self.old = f"{self.name}-old"
        self.new = f"{self.name}-new"
        self.volume = f"{self.name}-data"
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.mark = Path(scratch.name) / "half-a-copy"
        self.addCleanup(_docker, "volume", "rm", "--force", self.volume, may_fail=True)
        made = (self.old, self.new, f"{self.old}-looking")
        self.addCleanup(_docker, "rm", "--force", *made, may_fail=True)

    def database(self, name: str, *arguments: str) -> str:
        """
        Args:
            name: a running container.
            arguments: the bookmark to save, or none to read them all.

        Returns:
            The bookmarks, as the user of the app reads them.
        """
        program = read_text(str(FIXTURES / "bookmarks.js"))
        asked = ["exec", "--user", OWNER, name, "node", "-e", program, "--"]
        return _docker(*asked, f"{FOLDER}/bookmarks.db", *arguments)

    def rights(self, name: str) -> str:
        """
        Args:
            name: a running container.

        Returns:
            Owner and mode of the folder and of the database.
        """
        asked = ["exec", name, "stat", "--format", "%u:%g %a %n"]
        return _docker(*asked, FOLDER, f"{FOLDER}/bookmarks.db")

    def keep(self) -> subprocess.CompletedProcess[str]:
        """
        Returns:
            The run of the guard, with the real ``container`` command.
        """
        return subprocess.run(
            [
                *(str(KEEP), self.old, self.volume, FOLDER),
                *(str(REFUSED), str(self.mark)),
            ],
            env={
                **os.environ,
                "PATH": f"{self.programs}{os.pathsep}{os.environ['PATH']}",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def asked(self, name: str, field: str) -> str:
        """
        Args:
            name: a container.
            field: a Go template over what the engine knows about it.
        """
        return _docker("inspect", "--type", "container", "--format", field, name)

    def state(self, name: str) -> str:
        return self.asked(name, "{{.State.Status}}")

    def exists(self, name: str) -> bool:
        return bool(_docker("ps", "--all", "--quiet", "--filter", f"name=^{name}$"))


@unittest.skipIf(BLOCKER, BLOCKER)
class TestKeptBookmarks(_WithTheEngine):
    def start(self, name: str, *mount: str) -> None:
        """
        Args:
            name: the container.
            mount: the options that put a volume into it.
        """
        app = read_text(str(FIXTURES / "app.sh"))
        started = ["run", "--detach", "--init", "--user", "0:0", "--name", name]
        _docker(*started, *mount, self.image, "sh", "-c", app)

    def mount(self) -> tuple[str, str]:
        return "--mount", f"type=volume,src={self.volume},dst={FOLDER}"

    def test_the_next_container_finds_the_bookmark_and_saves_another(self) -> None:
        self.start(self.old)
        self.database(self.old, ONE)
        rights = self.rights(self.old)
        kept = self.keep()
        self.assertEqual(0, kept.returncode, kept.stderr)
        self.assertIn("KEPT:", kept.stdout)
        self.assertFalse(self.exists(self.old), "it could take more bookmarks")
        asked = ["run", "--detach", "--init", "--user", OWNER, "--name", self.new]
        _docker(*asked, *self.mount(), self.image, "sleep", "600")
        self.assertEqual(rights, self.rights(self.new))
        self.assertEqual(ONE, self.database(self.new))
        both = self.database(self.new, TWO)
        self.assertEqual([ONE, TWO], both.split())

    def test_a_deploy_that_broke_off_after_the_copy_goes_on(self) -> None:
        self.start(self.old)
        self.database(self.old, ONE)
        self.keep()
        again = self.keep()
        self.assertEqual(0, again.returncode, again.stdout + again.stderr)
        self.start(self.new, *self.mount())
        self.assertEqual(ONE, self.database(self.new))

    def half_a_copy(self) -> None:
        self.start(self.new, *self.mount())
        self.database(self.new, "https://half.example")
        _docker("rm", "--force", self.new)
        self.mark.touch()

    def test_a_copy_that_a_reboot_ended_is_made_again(self) -> None:
        self.start(self.old)
        self.database(self.old, ONE)
        self.half_a_copy()
        kept = self.keep()
        self.assertEqual(0, kept.returncode, kept.stderr)
        self.assertFalse(self.mark.exists())
        self.start(self.new, *self.mount())
        self.assertEqual(ONE, self.database(self.new))

    def test_half_a_copy_without_its_container_stops_the_deploy(self) -> None:
        self.half_a_copy()
        refused = self.keep()
        self.assertEqual(REFUSED, refused.returncode, refused.stderr)
        self.assertIn(f"rm {self.mark}", refused.stdout)
        self.assertIn(self.volume, _docker("volume", "ls", "--quiet").split())

    def test_a_container_without_the_folder_is_named_and_runs_on(self) -> None:
        asked = ["run", "--detach", "--init", "--name", self.old, self.image]
        _docker(*asked, "sleep", "600")
        refused = self.keep()
        self.assertEqual(REFUSED, refused.returncode, refused.stderr)
        self.assertIn("holds no bookmarks", refused.stdout)
        self.assertIn(f"container rm --force {self.old}", refused.stdout)
        self.assertEqual("running", self.state(self.old))
        self.assertNotIn(self.volume, _docker("volume", "ls", "--quiet").split())

    def test_other_bookmarks_on_the_volume_stay_and_the_app_runs_on(self) -> None:
        self.start(self.new, *self.mount())
        self.database(self.new, "https://volume.example")
        _docker("rm", "--force", self.new)
        self.start(self.old)
        self.database(self.old, "https://container.example")
        refused = self.keep()
        self.assertEqual(REFUSED, refused.returncode, refused.stderr)
        self.assertEqual("running", self.state(self.old))
        self.assertEqual("https://container.example", self.database(self.old))
        self.start(self.new, *self.mount())
        self.assertEqual("https://volume.example", self.database(self.new))

    def test_a_container_with_the_volume_is_left_alone(self) -> None:
        self.start(self.old, *self.mount())
        self.database(self.old, ONE)
        kept = self.keep()
        self.assertEqual((0, ""), (kept.returncode, kept.stdout), kept.stderr)
        self.assertEqual("running", self.state(self.old))

    def test_a_first_deploy_has_nothing_to_keep(self) -> None:
        kept = self.keep()
        self.assertEqual((0, ""), (kept.returncode, kept.stdout), kept.stderr)
        self.assertNotIn(self.volume, _docker("volume", "ls", "--quiet").split())

    def test_the_commands_of_the_rescue_bring_the_bookmark_back(self) -> None:
        self.start(self.old)
        self.database(self.old, ONE)
        with tempfile.TemporaryFile() as saved:
            _docker("pause", self.old)
            copied = ["docker", "cp", f"{self.old}:{FOLDER}", "-"]
            subprocess.run(copied, stdout=saved, check=True)
            _docker("stop", "--time", "1", self.old)
            self.start(self.new, *self.mount())
            self.database(self.new)
            saved.seek(0)
            back = ["docker", "cp", "-", f"{self.new}:{PurePosixPath(FOLDER).parent}"]
            subprocess.run(back, stdin=saved, check=True, capture_output=True)
        _docker("restart", "--time", "1", self.new)
        both = self.database(self.new, TWO)
        self.assertEqual([ONE, TWO], both.split())


@unittest.skipIf(BLOCKER, BLOCKER)
class TestComposeMakesTheNextContainer(_WithTheEngine):
    def setUp(self) -> None:
        super().setUp()
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.project = Path(scratch.name)
        shutil.copy(FIXTURES / "Dockerfile", self.project)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.tag = f"{self.name}:test"
        self.addCleanup(_docker, "image", "rm", "--force", self.tag, may_fail=True)
        self.addCleanup(self.compose, "down", "--remove-orphans")
        text = _render.templated(ROLE.name, ROLE_FILE_TEMPL_COMPOSE, COMPOSE)
        self.rendered = load_yaml_str(text)

    def compose(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.command(*arguments), capture_output=True, text=True, check=False
        )

    def command(self, *arguments: str) -> list[str]:
        """
        Args:
            arguments: what a role hands to its ``compose`` command.
        """
        at = ["--chdir", str(self.project), "--project", self.name]
        return [sys.executable, str(WRAPPER), *at, *arguments]

    def write(self, with_the_volume: bool, **build: str) -> None:
        """Write the rendered service with names, a port and an image of its own.

        Args:
            with_the_volume: whether the file is that of this role, or that of
                the deploy before the role had the volume.
            build: further keys of the build.
        """
        service: dict[str, Any] = {
            **self.rendered["services"][SERVICE],
            "image": self.tag,
            "container_name": self.old,
            "ports": [f"127.0.0.1:{self.port}:3000"],
        }
        service["build"] = {**service["build"], **build}
        for key in ("env_file", "logging", "networks"):
            service.pop(key)
        model: dict[str, Any] = {"services": {SERVICE: service}}
        if with_the_volume:
            ((key, volume),) = (
                (key, volume)
                for key, volume in self.rendered["volumes"].items()
                if service["volumes"] == [f"{key}:{FOLDER}"]
            )
            model["volumes"] = {key: {**volume, "name": self.volume}}
        else:
            service.pop("volumes")
        dump_yaml(self.project / "compose.yml", model)

    def build(self) -> None:
        build = self.command("build")
        fetch(self, build, PULL_SECONDS, "the image of the test", **SAID)

    def up(self) -> None:
        done = self.compose("up", "-d", "--force-recreate", "--remove-orphans")
        self.assertEqual(0, done.returncode, done.stderr)

    def deploy_before_the_volume(self) -> None:
        self.write(with_the_volume=False)
        self.build()
        self.up()
        self.database(self.old, ONE)

    def guard(self) -> None:
        kept = self.keep()
        self.assertEqual(0, kept.returncode, kept.stdout + kept.stderr)

    def test_the_old_deploy_becomes_the_new_one_and_keeps_its_bookmark(self) -> None:
        self.deploy_before_the_volume()
        self.assertEqual("0", self.asked(self.old, "{{len .Mounts}}"))
        self.guard()
        self.assertFalse(self.exists(self.old))
        label = '{{index .Labels "com.docker.compose.project"}}'
        made_by = _docker("volume", "inspect", "--format", label, self.volume)
        self.assertEqual("", made_by, "Compose knows this volume")
        self.write(with_the_volume=True)
        self.build()
        self.up()
        self.assertEqual("running", self.state(self.old))
        self.assertEqual(ONE, self.database(self.old))
        self.database(self.old, TWO)
        self.guard()
        self.up()
        self.assertEqual([ONE, TWO], self.database(self.old).split())

    def test_a_deploy_after_a_build_that_failed_goes_on(self) -> None:
        self.deploy_before_the_volume()
        self.guard()
        self.write(with_the_volume=True, target="missing")
        self.assertNotEqual(0, self.compose("build").returncode)
        self.guard()
        self.write(with_the_volume=True)
        self.build()
        self.up()
        self.assertEqual(ONE, self.database(self.old))


if __name__ == "__main__":
    unittest.main()
