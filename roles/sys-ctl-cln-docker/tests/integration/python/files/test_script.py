# covers: roles/sys-ctl-cln-docker/files/shell/script.sh
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-cln-docker/files/shell/script.sh"
FIXTURES = Path(__file__).parent / "fixtures"
CLASSIC_STORE = "[[Backing Filesystem extfs] [Supports d_type true]]"
CONTAINERD_STORE = "[[driver-type io.containerd.snapshotter.v1]]"


class TestCleanupScript(unittest.TestCase):
    def prunes(self, driver, *, root, containerd, other):
        """
        Args:
            driver: what Docker answers about its storage driver.
            root: usage in percent of the filesystem below the Docker data root,
                ``None`` when ``df`` cannot read it.
            containerd: usage of the filesystem below the directory of containerd.
            other: usage of another filesystem of the host.

        Returns:
            The ``container`` calls the script made with a limit of 80 %.
        """
        with tempfile.TemporaryDirectory() as raw:
            host = Path(raw)
            programs = host / "bin"
            usage = host / "usage"
            store = host / "containerd"
            for directory in (programs, usage, store):
                directory.mkdir()
            (programs / "container").symlink_to(FIXTURES / "container.sh")
            (programs / "df").symlink_to(FIXTURES / "df.sh")
            (programs / "systemctl").symlink_to(str(shutil.which("true")))
            for name, percent in (
                ("docker", root),
                (store.name, containerd),
                ("backup", other),
            ):
                if percent is not None:
                    (usage / name).write_text(f"{percent}%\n")
            calls = host / "calls"
            subprocess.run(
                ["sh", str(SCRIPT), "80"],
                check=True,
                capture_output=True,
                env={
                    "PATH": f"{programs}:{os.environ['PATH']}",
                    "CONTAINERD_ROOT": str(store),
                    "STUB_CALLS": str(calls),
                    "STUB_DATA_ROOT": "/srv/docker",
                    "STUB_DRIVER_STATUS": driver,
                    "STUB_USAGE": str(usage),
                    "SYS_SERVICE_CLEANUP_ANONYMOUS_VOLUMES": "volumes.service",
                },
            )
            return read_text(str(calls)).splitlines()

    def test_a_full_foreign_filesystem_keeps_the_unused_images(self):
        self.assertEqual(
            self.prunes(CLASSIC_STORE, root=40, containerd=0, other=99),
            ["system prune -f"],
        )

    def test_a_full_data_root_drops_every_unused_image(self):
        self.assertEqual(
            self.prunes(CLASSIC_STORE, root=81, containerd=0, other=10),
            ["system prune -a -f"],
        )

    def test_the_limit_itself_is_still_within(self):
        self.assertEqual(
            self.prunes(CLASSIC_STORE, root=80, containerd=0, other=10),
            ["system prune -f"],
        )

    def test_a_full_containerd_image_store_drops_every_unused_image(self):
        self.assertEqual(
            self.prunes(CONTAINERD_STORE, root=40, containerd=81, other=10),
            ["system prune -a -f"],
        )

    def test_a_full_foreign_filesystem_keeps_the_images_of_containerd(self):
        self.assertEqual(
            self.prunes(CONTAINERD_STORE, root=40, containerd=40, other=99),
            ["system prune -f"],
        )

    def test_containerd_without_the_images_of_docker_is_a_foreign_filesystem(self):
        self.assertEqual(
            self.prunes(CLASSIC_STORE, root=40, containerd=99, other=10),
            ["system prune -f"],
        )

    def test_a_usage_nobody_can_read_fails_instead_of_counting_as_room(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.prunes(CLASSIC_STORE, root=None, containerd=0, other=10)


if __name__ == "__main__":
    unittest.main()
