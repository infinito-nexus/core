from __future__ import annotations

import hashlib
import tomllib
import unittest

from utils.cache.files import read_text

from ._render import DOCKERFILE, PROXMOX, ROLE, render

LAUNCHER_PATH = ROLE / "files" / "shell" / "proxmox-launcher.sh"
LAUNCHER = read_text(str(LAUNCHER_PATH))
ANSWER = read_text(str(ROLE / "files" / "image" / "answer.toml"))
FIRST_BOOT = read_text(str(ROLE / "files" / "shell" / "first-boot.sh"))
PLACEHOLDER = "@ROOT_PASSWORD_HASHED@"
FAKE_HASH = "$6$fakesalt$fakehash"
RESERVED = "example.invalid"
ISO_BYTES = b"proxmox installer iso\n"


def answer_findings(text: str) -> list[str]:
    """Args:
        text: an answer file.

    Returns:
        Every value in it that belongs to a deployment or breaks the unattended build.
    """
    findings = []
    if "{{" in text or "{%" in text:
        findings.append("templated value")
    answer = tomllib.loads(text)
    general = answer["global"]
    if general.get("reboot-mode") != "power-off":
        findings.append(f"reboot-mode {general.get('reboot-mode')!r}")
    if general.get("root-password-hashed") != PLACEHOLDER:
        findings.append("root-password-hashed is no build placeholder")
    if "root-password" in general:
        findings.append("plain root-password")
    for key in ("fqdn", "mailto"):
        domain = str(general.get(key, "")).rsplit("@", 1)[-1]
        if domain != RESERVED and not domain.endswith(f".{RESERVED}"):
            findings.append(f"{key} {general.get(key)!r} outside {RESERVED}")
    if answer.get("first-boot", {}).get("source") != "from-iso":
        findings.append("no first-boot hook from the ISO")
    return findings


class TestImageBuild(unittest.TestCase):
    PIN = hashlib.sha256(ISO_BYTES).hexdigest()

    def test_the_pin_reaches_the_image(self):
        dockerfile = render(DOCKERFILE, "vm")
        self.assertIn(
            'printf \'%s\\n\' "${PROXMOX_ISO_SHA256}" > "${PROXMOX_LAUNCHER_SHARE}/iso.sha256"',
            dockerfile,
        )
        self.assertIn('test -n "${PROXMOX_ISO_SHA256}"', dockerfile)
        self.assertRegex(PROXMOX["ve"]["iso"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(
            PROXMOX["ve"]["iso"]["file"], r"^proxmox-ve_\d+\.\d+-\d+\.iso$"
        )

    def test_negative_control_a_deploy_value_in_the_answer_file_is_caught(self):
        for old, new in (
            ('reboot-mode = "power-off"', 'reboot-mode = "reboot"'),
            (f'"{PLACEHOLDER}"', '"$6$real$hash"'),
            ('fqdn = "pve.example.invalid"', 'fqdn = "pve.{{ DOMAIN_PRIMARY }}"'),
            ('mailto = "root@example.invalid"', 'mailto = "admin@example.org"'),
        ):
            mutant = ANSWER.replace(old, new)
            self.assertNotEqual(mutant, ANSWER, old)
            self.assertNotEqual(answer_findings(mutant), [], new)


if __name__ == "__main__":
    unittest.main()
