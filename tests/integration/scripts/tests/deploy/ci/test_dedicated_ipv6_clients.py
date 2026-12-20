from __future__ import annotations

import re
import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "ci" / "dedicated.sh"
RESOLVER = PROJECT_ROOT / "scripts" / "meta" / "resolve" / "image" / "service_ref.sh"
CALL = re.compile(r'service_ref\.sh" (\S+) (\S+) mirror')


def _upstream(role: str, service: str) -> str:
    """
    Args:
        role: the role whose meta/services.yml declares the image.
        service: the service key of the image.

    Returns:
        The declared ``<image>:<version>``.
    """
    return subprocess.run(
        ["bash", str(RESOLVER), role, service, "upstream"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


class TestIpv6ProbeClients(unittest.TestCase):
    def test_the_probe_clients_resolve_to_a_debian_and_an_alpine_python(self):
        calls = CALL.findall(read_text(str(SCRIPT)))
        self.assertEqual(
            [
                ("sys-svc-container", "ipv6-glibc-client"),
                ("sys-svc-container", "ipv6-musl-client"),
            ],
            calls,
        )
        glibc, musl = (_upstream(role, service) for role, service in calls)
        self.assertRegex(glibc, r"^python:[0-9.]+-slim$")
        self.assertRegex(musl, r"^python:[0-9.]+-alpine[0-9.]+$")


if __name__ == "__main__":
    unittest.main()
