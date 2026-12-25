from __future__ import annotations

import importlib
import re
import unittest

_unit = importlib.import_module("roles.web-app-proxmox.tests.unit.python.test_launcher")
FIRST_BOOT = _unit.FIRST_BOOT
SPEC_FORMATS = _unit.SPEC_FORMATS
VARS = _unit.VARS

RECORD_PATH = re.compile(r"^RECORD=(\S+)$", re.MULTILINE)
IMAGE_MEASURE = 'image_digests="$(measure image)"'
DEPLOYED_MEASURE = "\tmeasure deployed\n"
ADMIT_LAUNCHER = ">>/root/.ssh/authorized_keys"
REGENERATION_STEPS = (
    "rm -f /etc/ssh/ssh_host_*",
    "rm -f /etc/machine-id",
    "pvecm updatecerts --force",
    'usermod -p "$root_hash" root',
)


def order_findings(hook: str) -> list[str]:
    """Args:
        hook: text of the first-boot hook.

    Returns:
        Every regeneration step the image measurement does not precede or the deployed one does not follow, and a launcher key admitted before the record exists.
    """
    image, deployed, admit = (
        hook.find(IMAGE_MEASURE),
        hook.find(DEPLOYED_MEASURE),
        hook.find(ADMIT_LAUNCHER),
    )
    if min(image, deployed, admit) < 0:
        return ["the hook measures no image, no deployment or admits no launcher key"]
    findings = []
    for step in REGENERATION_STEPS:
        at = hook.find(step)
        if not image < at < deployed:
            findings.append(f"{step!r} is not between both measurements")
    if not deployed < admit:
        findings.append("the launcher key is admitted before the record is written")
    if (
        "\tprintf '%s\\n' \"$image_digests\"\n" not in hook
        or '} >"$RECORD"' not in hook
    ):
        findings.append("the record does not hold the image measurement")
    return findings


class TestFirstBootRecord(unittest.TestCase):
    def test_the_hook_measures_the_image_first_and_admits_the_launcher_last(self):
        self.assertEqual(order_findings(FIRST_BOOT), [])

    def test_negative_control_a_late_image_measurement_is_caught(self):
        mutant = FIRST_BOOT.replace(f"{IMAGE_MEASURE}\n\n", "", 1).replace(
            "pvecm updatecerts --force\n",
            f"pvecm updatecerts --force\n{IMAGE_MEASURE}\n",
            1,
        )
        self.assertNotEqual(mutant, FIRST_BOOT)
        self.assertIn(
            "'rm -f /etc/ssh/ssh_host_*' is not between both measurements",
            order_findings(mutant),
        )

    def test_negative_control_an_early_launcher_key_is_caught(self):
        admit = "printf '%s\\n' \"$authorized_key\" >>/root/.ssh/authorized_keys\n"
        mutant = FIRST_BOOT.replace(admit, "").replace(
            f"{IMAGE_MEASURE}\n", f"{IMAGE_MEASURE}\n{admit}", 1
        )
        self.assertNotEqual(mutant, FIRST_BOOT)
        self.assertIn(
            "the launcher key is admitted before the record is written",
            order_findings(mutant),
        )

    def test_the_role_hands_the_record_to_the_spec(self):
        self.assertEqual(
            RECORD_PATH.search(FIRST_BOOT).group(1),
            VARS["PROXMOX_FIRST_BOOT_DIGESTS_FILE"],
        )
        self.assertEqual(
            set(re.findall(r"printf '%s\.(\w+)=%s\\n'", FIRST_BOOT)), set(SPEC_FORMATS)
        )

    def test_negative_control_a_record_the_role_does_not_read_is_caught(self):
        path = VARS["PROXMOX_FIRST_BOOT_DIGESTS_FILE"]
        mutant = FIRST_BOOT.replace(
            f"RECORD={path}\n", "RECORD=/root/first-boot.digests\n"
        )
        self.assertNotEqual(mutant, FIRST_BOOT)
        self.assertNotEqual(RECORD_PATH.search(mutant).group(1), path)


if __name__ == "__main__":
    unittest.main()
