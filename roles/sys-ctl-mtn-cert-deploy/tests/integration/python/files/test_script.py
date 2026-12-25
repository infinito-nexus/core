from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-mtn-cert-deploy/files/shell/script.sh"
FIXTURES = Path(__file__).parent / "fixtures"


class TestCertDeploy(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.source = root / "live" / "example.test"
        self.source.mkdir(parents=True)
        self.archive = root / "archive"
        self.archive.mkdir()
        self.instance = root / "compose" / "mail stack"
        self.instance.mkdir(parents=True)
        self.certs = self.instance / "volumes" / "certs"
        self.stack = root / "stack"
        for folder in ("containers", "mounts"):
            (self.stack / folder).mkdir(parents=True)
        (self.stack / "services").touch()
        self.log = root / "compose.log"
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for name in ("compose", "docker"):
            (bin_dir / name).symlink_to(FIXTURES / f"{name}.sh")
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_STACK": str(self.stack),
            "compose_cmd": f"compose --chdir {shlex.quote(str(self.instance))} --project mail",
        }

    def renew(self, *names: str) -> None:
        """Lay certificates out the way certbot does: links into an archive.

        Args:
            names: the file names of the lineage; each file's text is its name.
        """
        for name in names:
            (self.archive / name).write_text(name)
            (self.source / name).symlink_to(self.archive / name)

    def service(self, name: str, *mounts: str, stopped: bool) -> None:
        """
        Args:
            name: the compose service to add to the stack.
            mounts: the host paths its container mounts.
            stopped: whether the service has no container.
        """
        with (self.stack / "services").open("a") as services:
            services.write(f"{name}\n")
        container = "" if stopped else f"id-{name}\n"
        (self.stack / "containers" / name).write_text(container)
        (self.stack / "mounts" / f"id-{name}").write_text(
            "".join(f"{mount}\n" for mount in mounts)
        )

    def deploy(self, instance: Path | str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", str(SCRIPT), str(self.source), str(instance)],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def compose_calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        text = self.log.read_text()  # nocheck: cache-read tempdir
        return [shlex.split(line) for line in text.splitlines()]

    def restarted(self) -> list[list[str]]:
        """Returns:
        The services of each restart, in call order.
        """
        return [
            call[call.index("restart") + 1 :]
            for call in self.compose_calls()
            if "restart" in call
        ]

    def deployed(self, name: str) -> str:
        return (self.certs / name).read_text()  # nocheck: cache-read tempdir

    def test_a_certbot_lineage_serves_the_full_chain_and_not_the_bare_leaf(
        self,
    ) -> None:
        self.renew("cert.pem", "chain.pem", "fullchain.pem", "privkey.pem")
        done = self.deploy(instance=self.instance)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            (self.deployed("cert.pem"), self.deployed("key.pem")),
            ("fullchain.pem", "privkey.pem"),
            "a mail client that gets only the leaf cannot build the chain",
        )

    def test_the_deployed_files_do_not_point_back_out_of_the_mounted_folder(
        self,
    ) -> None:
        self.renew("fullchain.pem", "privkey.pem")
        self.deploy(instance=self.instance)
        links = [entry.name for entry in self.certs.iterdir() if entry.is_symlink()]
        self.assertEqual(links, [], "a container cannot follow a link to the host")

    def test_a_source_that_already_uses_the_target_names_is_deployed(self) -> None:
        self.renew("cert.pem", "key.pem")
        self.service("front", str(self.certs), stopped=False)
        done = self.deploy(instance=self.instance)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            (self.deployed("cert.pem"), self.deployed("key.pem")),
            ("cert.pem", "key.pem"),
        )
        self.assertEqual(self.restarted(), [["front"]])

    def test_a_source_without_a_private_key_fails_before_any_restart(self) -> None:
        self.renew("cert.pem", "chain.pem", "fullchain.pem")
        self.service("front", str(self.certs), stopped=False)
        done = self.deploy(instance=self.instance)
        self.assertNotEqual(done.returncode, 0, "a source without a key passed")
        self.assertEqual(
            self.compose_calls(), [], "the stack was touched without a usable key"
        )

    def test_only_running_services_that_mount_the_certificates_restart(self) -> None:
        self.renew("fullchain.pem", "privkey.pem")
        self.service("webmail", stopped=True)
        self.service("front", "/srv/overrides", str(self.certs), stopped=False)
        self.service(
            "imap", f"{self.certs}-old", str(self.instance / "volumes"), stopped=False
        )
        self.service("smtp", str(self.certs), stopped=False)
        done = self.deploy(instance=self.instance)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.restarted(), [["front", "smtp"]])

    def test_a_stack_without_a_consumer_succeeds_without_a_restart(self) -> None:
        self.renew("fullchain.pem", "privkey.pem")
        self.service("imap", "/srv/mail", stopped=False)
        done = self.deploy(instance=self.instance)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.restarted(), [])

    def test_a_trailing_slash_on_the_instance_folder_still_finds_the_consumer(
        self,
    ) -> None:
        self.renew("fullchain.pem", "privkey.pem")
        self.service("front", str(self.certs), stopped=False)
        self.deploy(instance=f"{self.instance}/")
        self.assertEqual(self.restarted(), [["front"]])

    def test_every_compose_call_keeps_a_project_folder_with_a_space_in_one_piece(
        self,
    ) -> None:
        self.renew("fullchain.pem", "privkey.pem")
        self.service("front", str(self.certs), stopped=False)
        self.deploy(instance=self.instance)
        prefix = ["compose", "--chdir", str(self.instance), "--project", "mail", "--"]
        calls = self.compose_calls()
        self.assertEqual([call[: len(prefix)] for call in calls], [prefix] * 3)

    def test_without_a_compose_command_nothing_is_copied(self) -> None:
        self.renew("fullchain.pem", "privkey.pem")
        done = self.deploy(compose_cmd="", instance=self.instance)
        self.assertNotEqual(
            done.returncode, 0, "the run passed without a compose command"
        )
        self.assertFalse(
            self.certs.exists(), "files were replaced that no service would reload"
        )

    def test_a_stack_that_cannot_list_its_services_fails_the_run(self) -> None:
        self.renew("fullchain.pem", "privkey.pem")
        self.service("front", str(self.certs), stopped=False)
        (self.stack / "fails").write_text("ps")
        done = self.deploy(instance=self.instance)
        self.assertNotEqual(
            done.returncode, 0, "a stack nobody could look into counts as served"
        )

    def test_a_refused_restart_fails_the_run(self) -> None:
        self.renew("fullchain.pem", "privkey.pem")
        self.service("front", str(self.certs), stopped=False)
        (self.stack / "fails").write_text("restart")
        done = self.deploy(instance=self.instance)
        self.assertEqual(self.restarted(), [["front"]])
        self.assertNotEqual(
            done.returncode, 0, "the services still serve the old certificate"
        )


if __name__ == "__main__":
    unittest.main()
