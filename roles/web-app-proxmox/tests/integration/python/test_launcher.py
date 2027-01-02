from __future__ import annotations

import importlib
import os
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
GUEST_FAKES = FIXTURES / "launcher"
MEASURE = FIXTURES / "measure.sh"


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
        self.assertEqual(
            sorted(SPEC_FORMATS),
            ["machine_id", "node_certificate", "root_ca", "root_hash", "ssh_host_keys"],
        )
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


if __name__ == "__main__":
    unittest.main()
