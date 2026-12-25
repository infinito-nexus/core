import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-hlth-volumes/files/shell/script.sh"
NFS_PORT = "/2049"

BOOTSTRAP = "/var/www/bootstrap"
VOL_A = "a" * 64
VOL_B = "b" * 64
NFS_DRIVER = {"STUB_NFS_TYPE": "nfs", "STUB_NFS_OPTIONS": "addr=127.0.0.1"}

CONTAINER_STUB = """#!/usr/bin/env bash
if [ "$1" = "volume" ] && [ "$2" = "ls" ]; then
\tif [[ "$*" == *"driver=local"* ]]; then
\t\tif [ -n "$STUB_NFS_VOLUMES" ]; then
\t\t\tprintf '%s\\n' $STUB_NFS_VOLUMES
\t\tfi
\t\texit 0
\tfi
\tprintf '%s\\n' $STUB_VOLUMES
\texit 0
fi
if [ "$1" = "volume" ] && [ "$2" = "inspect" ]; then
\tcase "$*" in
\t\t*Options.type*) printf '%s\\n' "$STUB_NFS_TYPE" ;;
\t\t*Options.device*) printf ':/export\\n' ;;
\t\t*Options.o*) printf '%s\\n' "$STUB_NFS_OPTIONS" ;;
\tesac
\texit 0
fi
if [ "$1" = "ps" ]; then
\targs="$*"
\tvol="${args##*volume=}"
\tif [[ "$args" == *-aq* ]]; then
\t\teval "printf '%s\\n' \\$STUB_CONTAINERS_${vol}"
\telse
\t\teval "printf '%s\\n' \\$STUB_RUNNING_${vol}"
\tfi
\texit 0
fi
if [ "$1" = "inspect" ]; then
\tif [[ "$5" == *Mounts* ]]; then
\t\teval "printf '%s' \\"\\$STUB_MOUNT_$6\\""
\telse
\t\tprintf '/%s' "$6"
\tfi
\texit 0
fi
exit 0
"""


class TestHlthVolumesScript(unittest.TestCase):
    def setUp(self):
        self.server = self.enterContext(socket.socket())
        self.server.bind(("127.0.0.1", 0))

    def run_script(
        self,
        *,
        volumes,
        containers,
        mounts,
        running=None,
        whitelist="",
        nfs=(),
        **driver,
    ):
        """Run the health script against a stubbed container CLI.

        Args:
            volumes: volume names `container volume ls` reports.
            containers: volume name -> space separated container ids holding it.
            mounts: container id -> destination the volume is mounted at.
            running: volume name -> the subset of those ids still running; a
                volume absent here has no running container left.
            whitelist: value for the script's only positional argument.
            nfs: nfs-backed volume names; their server is ``self.server``, which
                refuses the connection until it listens.
            driver: driver options of the volumes in nfs that differ from
                NFS_DRIVER.

        Returns:
            Tuple of the exit code and stdout.
        """
        running = running or {}
        source = read_text(str(SCRIPT))
        self.assertIn(NFS_PORT, source)
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp)
            script = bin_dir / "script.sh"
            script.write_text(
                source.replace(NFS_PORT, f"/{self.server.getsockname()[1]}")
            )
            stub = bin_dir / "container"
            stub.write_text(CONTAINER_STUB)
            stub.chmod(0o755)
            env = dict(os.environ)
            env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
            env["STUB_VOLUMES"] = " ".join(volumes)
            env["STUB_NFS_VOLUMES"] = " ".join(nfs)
            env.update(NFS_DRIVER | driver)
            for volume, ids in containers.items():
                env[f"STUB_CONTAINERS_{volume}"] = ids
                env[f"STUB_RUNNING_{volume}"] = running.get(volume, "")
            for container_id, destination in mounts.items():
                env[f"STUB_MOUNT_{container_id}"] = destination
            done = subprocess.run(
                ["bash", str(script), whitelist],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            return done.returncode, done.stdout

    def test_bootstrap_volume_on_a_stopped_container_is_skipped(self):
        code, out = self.run_script(
            volumes=[VOL_A],
            containers={VOL_A: "reaped"},
            mounts={"reaped": BOOTSTRAP},
            running={},
        )
        self.assertEqual(code, 0)
        self.assertIn("is a bootstrap volume", out)

    def test_bootstrap_volume_held_by_two_containers_is_skipped(self):
        code, out = self.run_script(
            volumes=[VOL_A],
            containers={VOL_A: "reaped live"},
            mounts={"reaped": BOOTSTRAP, "live": BOOTSTRAP},
            running={VOL_A: "live"},
        )
        self.assertEqual(code, 0)
        self.assertIn("is a bootstrap volume", out)

    def test_volume_mounted_elsewhere_is_reported(self):
        code, out = self.run_script(
            volumes=[VOL_B],
            containers={VOL_B: "live"},
            mounts={"live": "/data"},
        )
        self.assertEqual(code, 1)
        self.assertIn("at mount path /data", out)

    def test_whitelisted_volume_is_skipped(self):
        code, out = self.run_script(
            volumes=[VOL_B],
            containers={VOL_B: "live"},
            mounts={"live": "/data"},
            whitelist=VOL_B,
        )
        self.assertEqual(code, 0)
        self.assertIn("is whitelisted", out)

    def test_unused_volume_is_reported(self):
        code, out = self.run_script(volumes=[VOL_B], containers={}, mounts={})
        self.assertEqual(code, 1)
        self.assertIn("is not used by any container", out)

    def test_an_unreachable_nfs_server_fails_the_probe(self):
        code, _ = self.run_script(
            volumes=[VOL_B],
            containers={},
            mounts={},
            whitelist=VOL_B,
            nfs=[VOL_A],
        )
        self.assertEqual(code, 1)

    def test_a_listening_nfs_port_passes(self):
        self.server.listen(1)
        code, _ = self.run_script(
            volumes=[VOL_B],
            containers={},
            mounts={},
            whitelist=VOL_B,
            nfs=[VOL_A],
        )
        self.assertEqual(code, 0)

    def test_every_volume_of_the_whitelist_is_skipped(self):
        code, out = self.run_script(
            volumes=[VOL_A, VOL_B],
            containers={VOL_A: "live", VOL_B: "live"},
            mounts={"live": "/data"},
            whitelist=f"{VOL_A} {VOL_B}",
        )
        self.assertEqual(code, 0, out)

    def test_a_whitelisted_volume_does_not_hide_another_anonymous_one(self):
        code, out = self.run_script(
            volumes=[VOL_A, VOL_B],
            containers={VOL_A: "live", VOL_B: "live"},
            mounts={"live": "/data"},
            whitelist=VOL_A,
        )
        self.assertEqual(code, 1, out)
        self.assertIn(f"Volume {VOL_B} is used by container live", out)

    def test_an_nfs_volume_without_a_server_address_fails_the_probe(self):
        code, out = self.run_script(
            volumes=[VOL_B],
            containers={},
            mounts={},
            whitelist=VOL_B,
            nfs=["media"],
            STUB_NFS_OPTIONS="nfsvers=4.2,rw",
        )
        self.assertEqual(code, 1, out)
        self.assertIn("media", out)

    def test_a_local_volume_without_nfs_is_not_probed(self):
        code, out = self.run_script(
            volumes=[VOL_B],
            containers={},
            mounts={},
            whitelist=VOL_B,
            nfs=["media"],
            STUB_NFS_TYPE="<no value>",
        )
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
