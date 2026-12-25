from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SHELL = Path("roles/svc-cache-package/files/shell")
RETRY = Path("scripts/github/runner/pull_with_retry.sh")
FIXTURES = Path(__file__).parent / "fixtures"
IMAGE = "mirror.example/alpine:3.24"
HOSTS = "pypi.org registry.npmjs.org"


class TestCerts(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.checkout = root / "my checkout"
        (self.checkout / SHELL).mkdir(parents=True)
        for name in ("certs.sh", "cert-gen.sh"):
            shutil.copy(PROJECT_ROOT / SHELL / name, self.checkout / SHELL / name)
        self.bin = root / "bin"
        self.bin.mkdir()
        (self.bin / "docker").symlink_to(FIXTURES / "docker.sh")
        self.log = root / "docker.log"
        self.ca = root / "frontend ca"
        self.certs = root / "frontend certs"
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_FAILS": "",
        }
        self.settings = {
            "INFINITO_CACHE_PACKAGE_FRONTEND_CA_DIR": str(self.ca),
            "INFINITO_CACHE_PACKAGE_FRONTEND_CERTS_DIR": str(self.certs),
            "INFINITO_CACHE_PACKAGE_FRONTEND_INIT_IMAGE": IMAGE,
            "INFINITO_CACHE_TLS_HOSTS": HOSTS,
        }

    def issue(self, *without: str, **env: str) -> subprocess.CompletedProcess:
        """
        Args:
            without: settings to leave out of the environment.
            env: additional environment variables.
        """
        settings = {k: v for k, v in self.settings.items() if k not in without}
        return subprocess.run(
            ["bash", str(self.checkout / SHELL / "certs.sh")],
            env={**self.env, **settings, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        text = self.log.read_text()  # nocheck: cache-read tempdir
        return [shlex.split(line) for line in text.splitlines()]

    def container(self) -> tuple[list[str], list[str], list[str]]:
        """Returns:
        The ``-v`` and the ``-e`` values of the one container that ran, and
        what follows its image.
        """
        [run] = [call for call in self.calls() if call[:2] == ["docker", "run"]]
        values = {
            flag: [run[at + 1] for at, word in enumerate(run) if word == flag]
            for flag in ("-v", "-e")
        }
        return values["-v"], values["-e"], run[run.index(IMAGE) + 1 :]

    def test_the_container_runs_the_generator_of_this_checkout_on_the_host_folders(
        self,
    ) -> None:
        done = self.issue()
        self.assertEqual(done.returncode, 0, done.stderr)
        mounts, variables, command = self.container()
        generator = self.checkout / SHELL / "cert-gen.sh"
        self.assertEqual(
            sorted(mounts),
            sorted(
                [
                    f"{self.ca}:/ca",
                    f"{self.certs}:/certs",
                    f"{generator}:{command[-1]}:ro",
                ]
            ),
        )
        self.assertEqual(variables, [f"INFINITO_CACHE_TLS_HOSTS={HOSTS}"])

    def test_an_unreachable_registry_falls_back_to_the_image_on_the_host(self) -> None:
        done = self.issue(STUB_FAILS="pull")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([call[1] for call in self.calls()], ["pull", "run"])

    def test_a_checkout_with_the_retry_helper_pulls_through_it(self) -> None:
        helper = self.checkout / RETRY
        helper.parent.mkdir(parents=True)
        helper.symlink_to(FIXTURES / "docker.sh")
        for registry, fails in (("up", ""), ("down", IMAGE)):
            with self.subTest(registry=registry):
                self.log.unlink(missing_ok=True)
                done = self.issue(STUB_FAILS=fails)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(
                    [call[:2] for call in self.calls()],
                    [[helper.name, IMAGE], ["docker", "run"]],
                )

    def test_a_generator_that_fails_fails_the_host_script(self) -> None:
        done = self.issue(STUB_FAILS="run")
        self.assertNotEqual(
            done.returncode, 0, "the deploy goes on without certificates"
        )

    def test_a_missing_setting_stops_before_docker_is_asked(self) -> None:
        for name in self.settings:
            with self.subTest(missing=name):
                self.assertNotEqual(self.issue(name).returncode, 0)
                self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
