from __future__ import annotations

import io
import json
import tempfile
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from utils.cache.files import PROJECT_ROOT

HELPER = PROJECT_ROOT / "roles/web-app-semaphore/files/python/release/host.py"
GUARD = PROJECT_ROOT / "roles/web-app-semaphore/files/python/lockout_guard.py"
LOGIN = "admin"
ACCOUNTS = (LOGIN, "root", "app-control", "backup")
DIGEST = "/etc/infinito.nexus/federation.sha256"


def load(path, name):
    """Args:
    path: a helper file.
    name: the module name.

    Returns:
        The loaded module.
    """
    spec = spec_from_file_location(name, str(path))
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def public_key():
    """Returns:
    A fresh ``<type> <base64>`` public key line.
    """
    return (
        ed25519.Ed25519PrivateKey.generate()
        .public_key()
        .public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
        )
        .decode()
    )


def blob(line):
    """Args:
    line: a ``<type> <base64>`` public key line.

    Returns:
        Its ``(type, base64)``.
    """
    key_type, data = line.split()[:2]
    return key_type, data


class ReleaseHost:
    """Args:
    case: the running test case; the scratch host closes with it.
    """

    def __init__(self, case):
        scratch = tempfile.TemporaryDirectory()
        case.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.sudoers = self.root / "sudoers.d"
        self.sudoers.mkdir()
        for user in ACCOUNTS:
            (self.root / user / ".ssh").mkdir(parents=True)

    def home(self, user):
        directory = self.root / user
        return str(directory) if directory.is_dir() else None

    def keys(self, user):
        return self.root / user / ".ssh" / "authorized_keys"

    def write(self, path, lines, mode=0o600):
        path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
        path.chmod(mode)

    def snapshot(self):
        """Returns:
        ``{path: (bytes, mode)}`` of every file of the scratch host.
        """
        snapshot = {}
        for path in sorted(self.root.rglob("*")):  # nocheck: project-walk tempdir host
            if path.is_file():
                body = path.read_bytes()  # nocheck: cache-read tempdir
                snapshot[str(path)] = (body, path.stat().st_mode)
        return snapshot


class ReleaseHostTests(unittest.TestCase):
    def setUp(self):
        self.mod = load(HELPER, "release_host")
        self.host = ReleaseHost(self)
        self.agent = public_key()
        self.customer = public_key()
        self.other = public_key()
        self.second = public_key()
        self.agent_blob = self.agent.split()[1]

    def release(self, login=LOGIN):
        stdout = io.StringIO()
        arguments = self.mod.parser().parse_args(
            [
                "apply",
                "--login",
                login,
                "--app-control-user",
                "app-control",
                "--backup-user",
                "backup",
                "--agent-key",
                *blob(self.agent),
                "--federation-digest",
                DIGEST,
                "--monitoring",
            ]
        )
        code = self.mod.release(
            arguments,
            stdout,
            self.host.home,
            str(self.host.sudoers),
            self.mod.keygen_accepts,
            self.mod.Monitoring(self.host.root / "rootfs", arguments.federation_digest),
        )
        return code, json.loads(stdout.getvalue().splitlines()[-1])

    def quoted_customer_line(self):
        return (
            f'command="/bin/echo {self.agent} ",restrict,from="192.0.2.0/24" '
            f"{self.customer} customer@laptop"
        )

    def plant_platform(self, login_lines):
        self.host.write(self.host.keys(LOGIN), login_lines)
        self.host.write(
            self.host.keys("root"),
            [f"{self.agent} workspace", f'restrict,command="uptime" {self.other} ops'],
        )
        self.host.write(
            self.host.keys("app-control"),
            [f'restrict,command="/usr/bin/app-control ssh" {self.other} app-control'],
            0o644,
        )
        self.host.write(self.host.sudoers / "app-control", ["app-control ALL=(root)"])
        self.host.write(self.host.sudoers / "backup", ["backup ALL=(root) NOPASSWD:"])
        self.host.write(
            self.host.keys("backup"),
            [f'command="/home/backup/ssh-wrapper.sh" {self.other} backup'],
        )

    def test_release_refuses_a_platform_login_and_a_linked_key_file(self):
        self.plant_platform([f"{self.agent} workspace", self.customer])
        before = self.host.snapshot()
        code, result = self.release(login="backup")
        self.assertEqual(
            (code, result),
            (2, {"refused": "the login user backup is a platform account"}),
        )
        self.assertEqual(self.host.snapshot(), before)
        backup = self.host.keys("backup")
        backup.unlink()
        backup.symlink_to(self.host.keys(LOGIN))
        before = self.host.snapshot()
        code, result = self.release()
        self.assertEqual(code, 2)
        self.assertIn("is no file the release reads", result["refused"])
        self.assertEqual(self.host.snapshot(), before)

    def test_quoted_options_are_parsed_as_sshd_parses_them(self):
        agent = blob(self.agent)
        customer = blob(self.customer)
        cases = {
            self.agent: agent,
            f"  {self.agent} comment with spaces": agent,
            f'restrict,command="echo \\" {self.customer}" {self.agent} c': agent,
            self.quoted_customer_line(): customer,
            f'environment="X=a b",cert-authority {self.customer}': customer,
            f'command="echo {self.agent}': None,
            f"# {self.agent}": None,
            "": None,
        }
        for line, expected in cases.items():
            with self.subTest(line=line[:40]):
                self.assertEqual(self.mod.key_blob(line), expected)

    def test_negative_control_a_token_split_reads_the_agent_key_in_a_customer_line(
        self,
    ):
        guard = load(GUARD, "lockout_guard")
        line = self.quoted_customer_line()
        self.assertEqual(guard.key_blobs([line]), {blob(self.agent)})
        self.assertEqual(self.mod.key_blob(line), blob(self.customer))


if __name__ == "__main__":
    unittest.main()
