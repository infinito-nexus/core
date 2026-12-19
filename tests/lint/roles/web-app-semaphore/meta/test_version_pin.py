from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
SERVICES = ROLE / ROLE_FILE_META_SERVICES
FLOOR = (2, 20, 1)
RELEASE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
UBUNTU = "ubuntu"
UBUNTU_RELEASE = re.compile(r"^(?P<year>\d{2})\.(?P<month>\d{2})$")
LTS_MONTH = "04"


def egress_findings(egress):
    """Args:
    egress: ``services.egress`` of ``meta/services.yml``.

    Returns:
        Why the egress proxy is no local build on an Ubuntu LTS release: Squid
        reads the SNI it gates on only in the ``squid-openssl`` build the
        egress Dockerfile installs, and Ubuntu publishes no image of it.
    """
    image, version = egress.get("image"), str(egress.get("version"))
    match = UBUNTU_RELEASE.match(version)
    findings = []
    if not egress.get("custom"):
        findings.append("the egress proxy runs an upstream image, not its own build")
    if (
        image != UBUNTU
        or not match
        or match["month"] != LTS_MONTH
        or int(match["year"]) % 2
    ):
        findings.append(f"{image}:{version} is no {UBUNTU} LTS release")
    return findings


def pin_findings(version):
    """Args:
    version: ``semaphore.version`` of ``meta/services.yml``.

    Returns:
        Why the pin is no released tag of at least v2.20.1.
    """
    match = RELEASE.match(str(version))
    if not match:
        return [f"{version!r} is no release tag like v2.20.24"]
    if tuple(int(part) for part in match.groups()) < FLOOR:
        return [f"{version} is below v{'.'.join(map(str, FLOOR))}"]
    return []


class TestVersionPin(unittest.TestCase):
    def test_the_pin_is_a_release_of_at_least_2_20_1(self):  # nocheck: test.text-presence -- parses services.yml and validates the pin  # fmt: skip
        services = load_yaml_str(read_text(str(SERVICES)))
        self.assertEqual(pin_findings(services["semaphore"]["version"]), [])

    def test_negative_control_each_weaker_pin_is_reported(self):
        for version in (
            "v2.20.0",
            "v2.19.17",
            "develop",
            "latest",
            "v2.21.0-beta1",
            "2.20.24",
        ):
            with self.subTest(version):
                self.assertTrue(pin_findings(version))

    def test_the_egress_proxy_builds_on_an_ubuntu_lts_release(self):  # nocheck: test.text-presence -- parses services.yml and validates the pin  # fmt: skip
        egress = load_yaml_str(read_text(str(SERVICES)))["egress"]
        self.assertEqual(egress_findings(egress), [])

    def test_negative_control_an_upstream_or_non_lts_egress_is_reported(self):
        built = {"image": UBUNTU, "version": "24.04", "custom": "semaphore_egress"}
        for planted in (
            {**built, "version": "25.04"},
            {**built, "version": "24.10"},
            {**built, "version": "latest"},
            {**built, "version": "noble"},
            {**built, "image": "ubuntu/squid", "version": "6.6-24.04_beta"},
            {key: value for key, value in built.items() if key != "custom"},
        ):
            with self.subTest(planted):
                self.assertEqual(len(egress_findings(planted)), 1, planted)


if __name__ == "__main__":
    unittest.main()
