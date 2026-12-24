from __future__ import annotations

import base64
import importlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

_unit = importlib.import_module("roles.web-app-proxmox.tests.unit.python.test_launcher")
FIRST_BOOT = _unit.FIRST_BOOT
GUEST_FILES = _unit.GUEST_FILES
SHELL_FUNCTION = _unit.SHELL_FUNCTION
SPEC_FORMATS = _unit.SPEC_FORMATS
record_findings = _unit.record_findings
FIXTURES = Path(__file__).parent / "fixtures"
GUEST_FAKES = FIXTURES / "guest"
MEASURE = FIXTURES / "measure.sh"
GUEST_PATHS = ("/sys/firmware/", "/var/lib/", "/etc/", "/root/.ssh")
OTHER_PATH = re.compile(r"(?<![\w.{}$*%)])/(?!bin/sh|dev/null)[a-z]+/")
ITEM = "sys/firmware/qemu_fw_cfg/by_name/opt/nexus.infinito.proxmox/first-boot/raw"
RECORD = "var/lib/infinito/first-boot.digests"
ADMITTED = "root/.ssh/authorized_keys"
IMAGE_MARK = "of the image"
IMAGE_IDENTITY = (
    "etc/ssh/ssh_host_ecdsa_key",
    "etc/ssh/ssh_host_ecdsa_key.pub",
    "etc/ssh/ssh_host_ed25519_key",
    "etc/ssh/ssh_host_ed25519_key.pub",
    "etc/ssh/ssh_host_rsa_key",
    "etc/ssh/ssh_host_rsa_key.pub",
    "etc/machine-id",
    "etc/pve/authkey.pub",
    "etc/pve/local/pve-ssl.key",
    "etc/pve/local/pve-ssl.pem",
    "etc/pve/priv/authkey.key",
    "etc/pve/priv/pve-root-ca.key",
    "etc/pve/priv/pve-root-ca.srl",
    "etc/pve/pve-root-ca.pem",
    "var/lib/dbus/machine-id",
)
IMAGE_HOSTS = """127.0.0.1 localhost
192.0.2.10 pve.example.invalid pve
192.0.2.11 pve-backup.example.invalid
"""
HOST_KEY = "PRIVATE HOST KEY\nof the launcher\n"
VALUES = {
    "FQDN": "pve.example.org",
    "ROOT_HASH": "$6$salt$a/hash.with&signs",
    "AUTHORIZED_KEY": "ssh-ed25519 AAAAC3launcher launcher",
    "HOST_KEY": base64.b64encode(HOST_KEY.encode()).decode(),
}


def measured(hook: str, files: dict[str, str]) -> dict[str, str]:
    """Args:
        hook: text of the first-boot hook.
        files: guest files by path below ``/``, planted into a scratch root.

    Returns:
        The ``image.<item>`` lines the hook's ``measure`` writes for that guest, by key.
    """
    functions = "".join(SHELL_FUNCTION.findall(hook)).replace(
        "/etc/", "$FAKE_ROOT/etc/"
    )
    with tempfile.TemporaryDirectory() as tmp:
        guest = Path(tmp) / "guest"
        for name, content in files.items():
            path = guest / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        tools = Path(tmp) / "bin"
        tools.mkdir()
        for fake in GUEST_FAKES.glob("*.sh"):
            (tools / fake.stem).symlink_to(fake)
        result = subprocess.run(
            ["sh", str(MEASURE)],
            capture_output=True,
            text=True,
            check=True,
            env={
                "PATH": f"{tools}:{os.environ['PATH']}",
                "FAKE_ROOT": str(guest),
                "MEASURE_FUNCTIONS": functions,
            },
        )
    return dict(line.split("=", 1) for line in result.stdout.splitlines())


class TestFirstBootRecord(unittest.TestCase):
    def test_the_record_holds_the_spec_formats_and_no_secret(self):
        record = measured(FIRST_BOOT, GUEST_FILES)
        self.assertEqual(record_findings(record), [])
        self.assertRegex(
            record["image.ssh_host_keys"], r"^ED25519:SHA256:\S+,RSA:SHA256:\S+$"
        )

    def test_negative_control_a_raw_root_hash_in_the_record_is_caught(self):
        mutant = FIRST_BOOT.replace(
            '"$(digest "$(getent shadow root | cut -d: -f2)")"',
            '"$(getent shadow root | cut -d: -f2)"',
        )
        self.assertNotEqual(mutant, FIRST_BOOT)
        self.assertIn(
            "image.root_hash carries the root password hash",
            record_findings(measured(mutant, GUEST_FILES)),
        )

    def test_a_missing_value_stays_empty_and_fails_the_spec_format(self):
        missing = {"etc/machine-id", "etc/pve/local/pve-ssl.pem"}
        guest = {k: v for k, v in GUEST_FILES.items() if k not in missing}
        record = measured(FIRST_BOOT, guest)
        self.assertEqual(record["image.machine_id"], "")
        self.assertEqual(record["image.node_certificate"], "")
        self.assertEqual(
            record_findings(record),
            [
                "image.machine_id '' is malformed",
                "image.node_certificate '' is malformed",
            ],
        )

    def test_negative_control_a_digest_of_nothing_passes_the_spec_format(self):
        mutant = FIRST_BOOT.replace('[ -z "$1" ] || printf', "printf")
        self.assertNotEqual(mutant, FIRST_BOOT)
        guest = {k: v for k, v in GUEST_FILES.items() if k != "etc/machine-id"}
        value = measured(mutant, guest)["image.machine_id"]
        self.assertNotEqual(value, "")
        self.assertRegex(value, SPEC_FORMATS["machine_id"])


class TestFirstBoot(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.guest = root / "guest"
        for literal in GUEST_PATHS:
            self.assertIn(literal, FIRST_BOOT)
        hook = re.sub(
            "|".join(map(re.escape, GUEST_PATHS)),
            lambda path: f"{self.guest}{path[0]}",
            FIRST_BOOT,
        )
        self.assertEqual(
            OTHER_PATH.findall(hook.replace(str(self.guest), "GUEST")),
            [],
            "the hook would reach files of the machine that runs this test",
        )
        self.hook = root / "first-boot.sh"
        self.hook.write_text(hook)
        for name in IMAGE_IDENTITY:
            self.plant(name, f"{name} {IMAGE_MARK}\n")
        self.plant("etc/shadow", f"root:$6$salt${IMAGE_MARK}:19000:0:99999:7:::\n")
        self.plant("etc/hosts", IMAGE_HOSTS)
        (self.guest / "etc/ssh/sshd_config.d").mkdir()
        self.loaded = root / "loaded"
        self.loaded.mkdir()
        tools = root / "bin"
        tools.mkdir()
        for folder in ("guest", "first_boot"):
            for fake in (FIXTURES / folder).glob("*.sh"):
                (tools / fake.stem).unlink(missing_ok=True)
                (tools / fake.stem).symlink_to(fake)
        self.env = {
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "FAKE_ROOT": str(self.guest),
            "STUB_LOADED": str(self.loaded),
            "STUB_PVECM_STATUS": "0",
        }

    def plant(self, name: str, content: str) -> None:
        path = self.guest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def boot(self, values: dict[str, str], **env: str) -> subprocess.CompletedProcess:
        """
        Args:
            values: what the launcher hands the guest.
            env: replaces variables of the stubs.
        """
        self.plant(ITEM, "".join(f"{key}={text}\n" for key, text in values.items()))
        return subprocess.run(
            ["sh", str(self.hook)],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def booted(self) -> None:
        done = self.boot(VALUES)
        self.assertEqual(done.returncode, 0, done.stderr)

    def files(self, root: Path) -> dict[str, str]:
        """
        Args:
            root: folder to read.

        Returns:
            Every file below it but the launcher's values, by its path.
        """
        return {
            str(path.relative_to(root)): path.read_text()  # nocheck: cache-read tempdir
            for path in root.rglob("*")  # nocheck: project-walk tempdir
            if path.is_file() and path != self.guest / ITEM
        }

    def text(self, name: str) -> str:
        return self.files(self.guest).get(name, "")

    def test_no_file_of_the_guest_still_holds_an_identity_of_the_image(self) -> None:
        self.booted()
        kept = [n for n, text in self.files(self.guest).items() if IMAGE_MARK in text]
        self.assertEqual(kept, [])

    def test_the_guest_answers_with_the_host_key_the_launcher_pinned(self) -> None:
        self.booted()
        key = self.guest / "etc/ssh/ssh_host_ed25519_key"
        self.assertEqual(self.text("etc/ssh/ssh_host_ed25519_key"), HOST_KEY)
        self.assertEqual(
            oct(key.stat().st_mode & 0o777), "0o600", "sshd refuses a key others read"
        )

    def test_root_gets_the_new_password_hash_locked(self) -> None:
        self.booted()
        self.assertEqual(
            self.text("etc/shadow").split(":")[1], f"!{VALUES['ROOT_HASH']}"
        )

    def test_the_node_goes_by_the_name_of_the_deployment(self) -> None:
        self.booted()
        self.assertEqual(
            self.text("etc/hosts"),
            IMAGE_HOSTS.replace("pve.example.invalid", VALUES["FQDN"]),
        )

    def test_the_record_proves_that_every_identity_changed(self) -> None:
        self.booted()
        lines = self.text(RECORD).splitlines()
        record = dict(line.split("=", 1) for line in lines)
        for item in SPEC_FORMATS:
            with self.subTest(item=item):
                image, deployed = record[f"image.{item}"], record[f"deployed.{item}"]
                self.assertNotIn("", (image, deployed), lines)
                self.assertNotEqual(image, deployed)

    def test_the_restarted_services_run_on_the_new_identity(self) -> None:
        self.booted()
        for service, folder in (
            ("ssh", "ssh"),
            ("pvedaemon", "pve"),
            ("pveproxy", "pve"),
        ):
            with self.subTest(service=service):
                self.assertEqual(
                    self.files(self.loaded / service / folder),
                    self.files(self.guest / "etc" / folder),
                )

    def test_the_launcher_joins_the_keys_that_are_admitted_already(self) -> None:
        self.plant(ADMITTED, "ssh-ed25519 AAAAC3operator operator\n")
        self.booted()
        self.assertEqual(
            self.text(ADMITTED).splitlines(),
            ["ssh-ed25519 AAAAC3operator operator", VALUES["AUTHORIZED_KEY"]],
        )

    def test_a_guest_without_new_certificates_never_admits_the_launcher(self) -> None:
        done = self.boot(VALUES, STUB_PVECM_STATUS="1")
        self.assertNotEqual(done.returncode, 0, "the hook ignored the failure")
        self.assertEqual(self.text(ADMITTED), "")
        self.assertEqual(self.text(RECORD), "")

    def test_a_value_that_did_not_arrive_leaves_the_guest_as_it_was(self) -> None:
        before = self.files(self.guest)
        for missing in VALUES:
            with self.subTest(missing=missing):
                done = self.boot({k: v for k, v in VALUES.items() if k != missing})
                self.assertNotEqual(done.returncode, 0, "the guest booted without it")
                self.assertIn(missing, done.stderr)
                self.assertEqual(self.files(self.guest), before)

    def test_a_name_for_another_node_leaves_the_guest_as_it_was(self) -> None:
        before = self.files(self.guest)
        done = self.boot({**VALUES, "FQDN": "pve2.example.org"})
        self.assertNotEqual(done.returncode, 0, "the guest took a foreign name")
        self.assertIn("pve2.example.org", done.stderr)
        self.assertEqual(self.files(self.guest), before)


if __name__ == "__main__":
    unittest.main()
