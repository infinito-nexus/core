import re
import shutil
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from cli.administration.inventory.credentials.reset import cli as reset_cli
from cli.administration.inventory.credentials.reset.cli import (
    LEAK_FLAG,
    _backup,
    _mirror_host_vars,
    _parse_app_variants,
)
from cli.administration.inventory.ruamel_io import load_document

STAMPED = re.compile(r"^localhost\.yml\.\d{8}T\d{6}Z\.backup$")


class TestBackup(unittest.TestCase):
    def setUp(self):
        self.workdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.workdir, ignore_errors=True)
        self.host_vars_file = self.workdir / "localhost.yml"
        self.host_vars_file.write_text("TLS_ENABLED: true\n", encoding="utf-8")

    def test_the_copy_carries_a_utc_stamp(self):
        self.assertRegex(_backup(self.host_vars_file).name, STAMPED)

    def test_the_copy_holds_the_pre_rotation_content(self):
        copy = _backup(self.host_vars_file)
        self.host_vars_file.write_text("TLS_ENABLED: false\n", encoding="utf-8")
        content = copy.read_text(encoding="utf-8")  # nocheck: cache-read
        self.assertEqual(content, "TLS_ENABLED: true\n")

    def test_the_original_survives(self):
        _backup(self.host_vars_file)
        self.assertTrue(self.host_vars_file.exists())


class TestMirrorHostVars(unittest.TestCase):
    def setUp(self):
        self.host_vars_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.host_vars_dir, ignore_errors=True)
        self.source = self.host_vars_dir / "mgr-01.yml"
        self.source.write_text("rotated: true\n", encoding="utf-8")
        for host in ("wrk-01", "nfs-server"):
            (self.host_vars_dir / f"{host}.yml").write_text(
                "rotated: false\n", encoding="utf-8"
            )

    def test_every_other_host_gets_the_rotated_file(self):
        mirrored = _mirror_host_vars(self.host_vars_dir, self.source)
        self.assertEqual(mirrored, ["nfs-server", "wrk-01"])
        for host in mirrored:
            path = self.host_vars_dir / f"{host}.yml"
            self.assertEqual(
                path.read_text(encoding="utf-8"),  # nocheck: cache-read
                "rotated: true\n",
            )

    def test_a_kept_subtree_stays_with_its_own_host(self):
        self.source.write_text(
            "rotated: true\napplications:\n  svc-net-wireguard:\n"
            "    meshes:\n      swarm:\n        host: mgr-01\n",
            encoding="utf-8",
        )
        (self.host_vars_dir / "wrk-01.yml").write_text(
            "rotated: false\napplications:\n  svc-net-wireguard:\n"
            "    meshes:\n      swarm:\n        host: wrk-01\n",
            encoding="utf-8",
        )

        _mirror_host_vars(
            self.host_vars_dir, self.source, keep=["applications.svc-net-wireguard"]
        )

        content = (self.host_vars_dir / "wrk-01.yml").read_text(  # nocheck: cache-read
            encoding="utf-8"
        )
        self.assertIn("rotated: true", content)
        self.assertIn("host: wrk-01", content)
        self.assertNotIn("host: mgr-01", content)

    def test_a_host_without_the_kept_subtree_takes_the_source(self):
        self.source.write_text(
            "applications:\n  svc-net-wireguard:\n    meshes:\n"
            "      swarm:\n        host: mgr-01\n",
            encoding="utf-8",
        )

        _mirror_host_vars(
            self.host_vars_dir, self.source, keep=["applications.svc-net-wireguard"]
        )

        content = (self.host_vars_dir / "wrk-01.yml").read_text(  # nocheck: cache-read
            encoding="utf-8"
        )
        self.assertIn("host: mgr-01", content)

    def test_a_backup_is_not_mirrored_over(self):
        backup = _backup(self.source)
        _mirror_host_vars(self.host_vars_dir, self.source)
        content = backup.read_text(encoding="utf-8")  # nocheck: cache-read
        self.assertEqual(content, "rotated: true\n")
        self.assertNotIn(
            backup.stem, _mirror_host_vars(self.host_vars_dir, self.source)
        )


class TestLeakFlag(unittest.TestCase):
    def setUp(self):
        self.inventory_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.inventory_dir, ignore_errors=True)
        (self.inventory_dir / "host_vars").mkdir()
        self.host_vars_file = self.inventory_dir / "host_vars" / "localhost.yml"
        self.host_vars_file.write_text(
            f"{LEAK_FLAG}: true\napplications:\n  web-svc-loki: {{}}\n",
            encoding="utf-8",
        )
        (self.inventory_dir / ".password").write_text("vault\n", encoding="utf-8")

    def _rotate(self, *flags: str) -> object:
        with (
            mock.patch.object(reset_cli, "reset_credentials", return_value=0),
            mock.patch.object(
                reset_cli, "detect_project_root", return_value=self.inventory_dir
            ),
            mock.patch.object(reset_cli, "build_env_with_project_root"),
        ):
            reset_cli.main(
                ["--inventory-dir", str(self.inventory_dir), "--schema", *flags]
            )
        return load_document(self.host_vars_file)[LEAK_FLAG]

    def test_a_leaked_rotation_is_recorded_for_the_deploy(self):
        self.assertIs(True, self._rotate("--leaked"))

    def test_a_routine_rotation_clears_an_earlier_leak(self):
        self.assertIs(False, self._rotate())


class TestParseAppVariants(unittest.TestCase):
    def test_an_absent_value_is_empty(self):
        self.assertEqual(_parse_app_variants(None), {})

    def test_indices_become_integers(self):
        self.assertEqual(_parse_app_variants('{"web-app-a": "2"}'), {"web-app-a": 2})

    def test_broken_json_aborts(self):
        with self.assertRaises(SystemExit):
            _parse_app_variants("{")

    def test_a_non_integer_index_aborts(self):
        with self.assertRaises(SystemExit):
            _parse_app_variants('{"web-app-a": "base"}')


if __name__ == "__main__":
    unittest.main()
