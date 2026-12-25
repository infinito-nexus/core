from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/sys-svc-container/files/shell/test-dns.sh"
FIXTURES = Path(__file__).parent / "fixtures"
DOCKER_SOCKET = "/var/run/docker.sock"
DOMAIN = "infinito.example"
SUBDOMAIN = f"foo.{DOMAIN}"
BUSYBOX = "busybox:1"
NODE = "node:26"
FOUND = "Non-authoritative answer:\nName:\t{name}\nAddress: 192.0.2.10\n"
NO_ADDRESS = "*** Can't find {name}: No answer\n"
SERVFAIL = "** server can't find {name}: SERVFAIL\n"


class TestDockerInDockerDns(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        docker_socket = self.root / "docker.sock"
        source = read_text(str(SCRIPT))
        self.assertIn(DOCKER_SOCKET, source)
        self.script = self.root / "test-dns.sh"
        self.script.write_text(source.replace(DOCKER_SOCKET, str(docker_socket)))
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(docker_socket))
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name in ("container", "node", "nslookup"):
            (bin_dir / name).symlink_to(FIXTURES / f"{name}.sh")
        (bin_dir / "sleep").symlink_to(shutil.which("true"))
        self.answers = self.root / "answers"
        self.answers.mkdir()
        for name in (DOMAIN, SUBDOMAIN):
            self.answer(name, FOUND)
        self.log = self.root / "images.log"
        self.log.touch()
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "BUSYBOX_IMAGE": BUSYBOX,
            "NODE_IMAGE": NODE,
            "DOMAIN": DOMAIN,
            "STUB_ANSWERS": str(self.answers),
            "STUB_INFOS": str(self.root / "infos"),
            "STUB_LOG": str(self.log),
            "STUB_NODE_STATUS": "0",
            "STUB_SILENT_INFOS": "0",
        }

    def answer(self, name: str, *answers: str) -> None:
        text = "\n".join(answer.format(name=name) for answer in answers)
        (self.answers / name).write_text(text)

    def check(self) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """
        Returns:
            The finished process and the images whose container ran.
        """
        done = subprocess.run(
            ["bash", str(self.script)],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        images = self.log.read_text()  # nocheck: cache-read tempdir
        return done, images.splitlines()

    def test_both_names_and_the_node_lookup_make_a_working_host(self) -> None:
        done, images = self.check()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(images, [BUSYBOX, NODE])

    def test_a_daemon_that_answers_late_is_waited_for(self) -> None:
        self.env["STUB_SILENT_INFOS"] = "3"
        done, _ = self.check()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_daemon_that_never_answers_fails_before_any_container_runs(self) -> None:
        self.env["STUB_SILENT_INFOS"] = "9999"
        done, images = self.check()
        self.assertNotEqual(done.returncode, 0, "a dead daemon passes as working")
        self.assertEqual(images, [])

    def test_a_name_without_an_address_fails_although_the_server_has_one(self) -> None:
        for name in (DOMAIN, SUBDOMAIN):
            with self.subTest(name=name):
                self.answer(name, NO_ADDRESS)
                done, _ = self.check()
                self.answer(name, FOUND)
                self.assertNotEqual(done.returncode, 0, "broken DNS passes as working")

    def test_a_servfail_beside_an_address_fails(self) -> None:
        for name in (DOMAIN, SUBDOMAIN):
            with self.subTest(name=name):
                self.answer(name, FOUND, SERVFAIL)
                done, _ = self.check()
                self.answer(name, FOUND)
                self.assertNotEqual(done.returncode, 0, "broken DNS passes as working")

    def test_a_failing_node_lookup_fails_although_nslookup_answered(self) -> None:
        self.env["STUB_NODE_STATUS"] = "1"
        done, _ = self.check()
        self.assertNotEqual(done.returncode, 0, "broken DNS passes as working")

    def test_an_empty_node_image_skips_only_the_node_lookup(self) -> None:
        self.env["NODE_IMAGE"] = ""
        done, images = self.check()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(images, [BUSYBOX])

    def test_a_forgotten_node_image_is_refused_instead_of_skipping_the_lookup(
        self,
    ) -> None:
        del self.env["NODE_IMAGE"]
        done, images = self.check()
        self.assertNotEqual(done.returncode, 0, "the lookup was skipped silently")
        self.assertIn("NODE_IMAGE", done.stderr)
        self.assertEqual(images, [])


if __name__ == "__main__":
    unittest.main()
