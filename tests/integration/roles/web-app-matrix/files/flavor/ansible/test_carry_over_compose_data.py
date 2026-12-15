from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from utils import PROJECT_ROOT

_task_environment = importlib.import_module(
    "tests.unit.python.roles.web-app-matrix.files.flavor.ansible.test_carry_over_compose_data"
)._task_environment
ROLE = PROJECT_ROOT / "roles" / "web-app-matrix"
SCRIPT = ROLE / "files" / "flavor" / "ansible" / "carry_over_compose_data.sh"
COMPOSE_KEY = "ed25519 a_CoMp c2VlZC1vZi10aGUtY29tcG9zZS1rZXk\n"
MDAD_KEY = "ed25519 a_MdAd c2VlZC1vZi10aGUtbWRhZC1rZXk\n"
MEDIA_FILE = Path("local_content") / "ab" / "cd" / "efghijklmnop"

FIXTURES = Path(__file__).parent / "fixtures"


def _content(path: Path) -> str:
    return path.read_text()  # nocheck: cache-read tempdir fixture the script just wrote


class _CarryOverCase(unittest.TestCase):
    params: ClassVar[dict[str, str]] = _task_environment()

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.volumes = self.tmp / "volumes"
        self.volumes.mkdir()
        self.log = self.tmp / "chown.log"
        self.log.touch()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name in ("container", "chown"):
            (self.bin / name).symlink_to(FIXTURES / f"{name}.sh")

    def _on(self, volume: str, mount: str, path: str) -> Path:
        relative = Path(self.params[path]).relative_to(self.params[mount])
        return self.volumes / self.params[volume] / relative

    def compose(self, param: str) -> Path:
        return self._on("MATRIX_COMPOSE_VOLUME", "MATRIX_COMPOSE_MOUNT", param)

    def mdad(self, param: str) -> Path:
        return self._on("MATRIX_MDAD_VOLUME", "MATRIX_MDAD_MOUNT", param)

    def seed_compose(self, *, key: bool = True, media: bool = True) -> None:
        (self.volumes / self.params["MATRIX_COMPOSE_VOLUME"]).mkdir(exist_ok=True)
        if key:
            self.compose("MATRIX_COMPOSE_SIGNING_KEY").write_text(COMPOSE_KEY)
        if media:
            media_file = self.compose("MATRIX_COMPOSE_MEDIA_STORE") / MEDIA_FILE
            media_file.parent.mkdir(parents=True)
            media_file.write_text("compose media")

    def run_script(self, *, fail_listing: bool = False) -> subprocess.CompletedProcess:
        env = {
            **os.environ,
            **self.params,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "STUB_VOLUMES": str(self.volumes),
            "STUB_LOG": str(self.log),
            "STUB_FAIL_LISTING": "1" if fail_listing else "",
        }
        return subprocess.run(
            ["/bin/bash", str(SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )


class TestAFreshHostIsLeftAlone(_CarryOverCase):
    def test_no_compose_volume_is_skipped(self) -> None:
        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SKIPPED", result.stdout)
        self.assertNotIn("COPIED", result.stdout)

    def test_no_compose_volume_creates_no_mdad_volume(self) -> None:
        self.run_script()

        self.assertFalse((self.volumes / self.params["MATRIX_MDAD_VOLUME"]).exists())

    def test_an_empty_compose_volume_creates_no_mdad_volume(self) -> None:
        self.seed_compose(key=False, media=False)

        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.volumes / self.params["MATRIX_MDAD_VOLUME"]).exists())


class TestASwitchCarriesTheHomeserverOver(_CarryOverCase):
    def setUp(self) -> None:
        super().setUp()
        self.seed_compose()

    def test_the_signing_key_keeps_its_key_id(self) -> None:
        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(_content(self.mdad("MATRIX_MDAD_SIGNING_KEY")), COMPOSE_KEY)
        self.assertIn("COPIED: signing key ed25519:a_CoMp", result.stdout)

    def test_the_media_store_is_copied(self) -> None:
        self.run_script()

        self.assertEqual(
            _content(self.mdad("MATRIX_MDAD_MEDIA_STORE") / MEDIA_FILE),
            "compose media",
        )

    def test_the_compose_volume_keeps_its_data(self) -> None:
        self.run_script()

        self.assertEqual(
            _content(self.compose("MATRIX_COMPOSE_SIGNING_KEY")), COMPOSE_KEY
        )
        self.assertTrue(
            (self.compose("MATRIX_COMPOSE_MEDIA_STORE") / MEDIA_FILE).is_file()
        )

    def test_no_staging_copy_is_left_behind(self) -> None:
        self.run_script()

        for param in ("MATRIX_MDAD_SIGNING_KEY", "MATRIX_MDAD_MEDIA_STORE"):
            with self.subTest(param=param):
                staging = self.mdad(param).with_name(
                    self.mdad(param).name + ".carry-over"
                )
                self.assertFalse(staging.exists())

    def test_the_copies_are_handed_to_the_synapse_user(self) -> None:
        self.run_script()

        owner = (
            f"{self.params['MATRIX_SYNAPSE_UID']}:{self.params['MATRIX_SYNAPSE_GID']}"
        )
        calls = _content(self.log).splitlines()
        key = f"{self.mdad('MATRIX_MDAD_SIGNING_KEY')}.carry-over"
        media = f"{self.mdad('MATRIX_MDAD_MEDIA_STORE')}.carry-over"
        self.assertIn(f"-- {owner} {key}", calls)
        self.assertIn(f"-R -- {owner} {media}", calls)
        self.assertIn(
            f"-- {owner} {self.mdad('MATRIX_MDAD_SIGNING_KEY').parent}", calls
        )

    def test_a_second_run_changes_nothing(self) -> None:
        self.run_script()

        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("COPIED", result.stdout)


class TestExistingMdadDataIsNeverOverwritten(_CarryOverCase):
    def setUp(self) -> None:
        super().setUp()
        self.seed_compose()

    def test_an_mdad_signing_key_is_kept(self) -> None:
        target = self.mdad("MATRIX_MDAD_SIGNING_KEY")
        target.parent.mkdir(parents=True)
        target.write_text(MDAD_KEY)

        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(_content(target), MDAD_KEY)
        self.assertIn("KEPT", result.stdout)
        self.assertIn("ed25519:a_MdAd", result.stdout)
        self.assertIn("ed25519:a_CoMp", result.stdout)

    def test_mdad_media_is_kept(self) -> None:
        own = self.mdad("MATRIX_MDAD_MEDIA_STORE") / "local_content" / "mdad"
        own.parent.mkdir(parents=True)
        own.write_text("mdad media")

        result = self.run_script()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(_content(own), "mdad media")
        self.assertFalse((self.mdad("MATRIX_MDAD_MEDIA_STORE") / MEDIA_FILE).exists())

    def test_an_empty_media_store_mdad_created_is_filled(self) -> None:
        self.mdad("MATRIX_MDAD_MEDIA_STORE").mkdir(parents=True)

        self.run_script()

        self.assertTrue((self.mdad("MATRIX_MDAD_MEDIA_STORE") / MEDIA_FILE).is_file())

    def test_a_staging_copy_of_an_interrupted_run_is_replaced(self) -> None:
        target = self.mdad("MATRIX_MDAD_MEDIA_STORE")
        stale = target.with_name(target.name + ".carry-over") / "half-copied"
        stale.parent.mkdir(parents=True)
        stale.write_text("partial")

        self.run_script()

        self.assertTrue((target / MEDIA_FILE).is_file())
        self.assertFalse((target / "half-copied").exists())
        self.assertFalse(stale.parent.exists())


class TestTheScriptFailsLoudly(_CarryOverCase):
    def test_a_failing_volume_listing_is_not_read_as_a_fresh_host(self) -> None:
        self.seed_compose()

        result = self.run_script(fail_listing=True)

        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("SKIPPED", result.stdout)

    def test_it_refuses_to_run_without_its_parameters(self) -> None:
        result = subprocess.run(
            ["/bin/bash", str(SCRIPT)],
            env={"PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("MATRIX_COMPOSE_VOLUME", result.stderr)


if __name__ == "__main__":
    unittest.main()
