# covers: ansible.cfg meta/distros.yml
import os
import re
import shutil
import stat
import tempfile
import unittest
import unittest.mock as mock
from datetime import UTC, datetime
from pathlib import Path

from cli.administration.inventory.credentials.reset import cli as reset_cli
from cli.administration.inventory.credentials.reset.cli import (
    LEAK_FLAG,
    _backup,
    _mirror_host_vars,
    _parse_app_variants,
)
from cli.administration.inventory.ruamel_io import load_document

MODULE = "cli.administration.inventory.credentials.reset.cli"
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

    def test_the_copy_is_readable_by_its_owner_only(self):
        self.host_vars_file.chmod(0o644)
        copy = _backup(self.host_vars_file)
        self.assertEqual(stat.S_IMODE(copy.stat().st_mode), 0o600)

    def test_the_copy_is_never_wider_than_the_source(self):
        self.host_vars_file.chmod(0o400)
        copy = _backup(self.host_vars_file)
        self.assertEqual(stat.S_IMODE(copy.stat().st_mode), 0o400)

    def test_two_copies_in_one_second_keep_both(self):
        with mock.patch(f"{MODULE}.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
            first = _backup(self.host_vars_file)
            self.host_vars_file.write_text("TLS_ENABLED: false\n", encoding="utf-8")
            second = _backup(self.host_vars_file)
        self.assertNotEqual(first, second)
        self.assertEqual(
            first.read_text(encoding="utf-8"),  # nocheck: cache-read
            "TLS_ENABLED: true\n",
        )

    def test_a_failed_copy_leaves_no_backup(self):
        with (
            mock.patch(
                f"{MODULE}.shutil.copyfileobj", side_effect=OSError("disk full")
            ),
            self.assertRaises(OSError),
        ):
            _backup(self.host_vars_file)
        self.assertEqual(list(self.host_vars_file.parent.glob("*.backup")), [])

    def test_the_copy_name_is_synced_beside_a_symlinked_source(self):
        other = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        real = other / "localhost.yml"
        self.host_vars_file.replace(real)
        self.host_vars_file.symlink_to(real)
        synced: list[int] = []
        real_fsync = os.fsync

        def record(descriptor):
            info = os.fstat(descriptor)
            if stat.S_ISDIR(info.st_mode):
                synced.append(info.st_ino)
            real_fsync(descriptor)

        with mock.patch("os.fsync", side_effect=record):
            copy = _backup(self.host_vars_file)

        self.assertEqual(copy.parent, self.workdir)
        self.assertEqual(synced, [self.workdir.stat().st_ino])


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

    def test_a_failed_write_keeps_the_kept_subtree_on_disk(self):
        self.source.write_text(
            "rotated: true\nansible_host: 10.0.0.1\n", encoding="utf-8"
        )
        worker = self.host_vars_dir / "wrk-01.yml"
        worker.write_text("rotated: false\nansible_host: 10.0.0.2\n", encoding="utf-8")

        with (
            mock.patch(
                f"{MODULE}.dump_document",
                side_effect=PermissionError("cannot keep group"),
            ),
            self.assertRaises(PermissionError),
        ):
            _mirror_host_vars(self.host_vars_dir, self.source, keep=["ansible_host"])

        self.assertEqual(
            worker.read_text(encoding="utf-8"),  # nocheck: cache-read
            "rotated: false\nansible_host: 10.0.0.2\n",
        )

    def test_a_meshed_worker_keeps_its_own_transport(self):
        self.source.write_text(
            "rotated: true\nansible_host: 10.100.0.1\nansible_user: administrator\n",
            encoding="utf-8",
        )
        (self.host_vars_dir / "wrk-01.yml").write_text(
            "rotated: false\nansible_host: 10.100.0.12\nansible_user: administrator\n",
            encoding="utf-8",
        )

        _mirror_host_vars(self.host_vars_dir, self.source)

        worker = load_document(self.host_vars_dir / "wrk-01.yml")
        self.assertTrue(worker["rotated"])
        self.assertEqual(worker["ansible_host"], "10.100.0.12")

    def test_a_host_off_the_mesh_does_not_take_the_managers_transport(self):
        self.source.write_text(
            "rotated: true\nansible_host: 10.100.0.1\nansible_connection: ssh\n",
            encoding="utf-8",
        )

        _mirror_host_vars(self.host_vars_dir, self.source)

        nfs = load_document(self.host_vars_dir / "nfs-server.yml")
        self.assertTrue(nfs["rotated"])
        self.assertNotIn("ansible_host", nfs)
        self.assertNotIn("ansible_connection", nfs)

    def test_the_managers_mesh_key_does_not_reach_a_host_without_one(self):
        self.source.write_text(
            "applications:\n  svc-net-wireguard:\n    secrets:\n      credentials:\n"
            "        mesh_private_key: manager-key\n",
            encoding="utf-8",
        )

        _mirror_host_vars(self.host_vars_dir, self.source)

        nfs = load_document(self.host_vars_dir / "nfs-server.yml")
        secrets = nfs["applications"]["svc-net-wireguard"]["secrets"]
        self.assertNotIn("mesh_private_key", secrets["credentials"])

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
