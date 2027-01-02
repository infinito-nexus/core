from __future__ import annotations

import importlib
import os
import subprocess
import unittest
from pathlib import Path

from ._script_shims import SCRIPTS_DIR

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.test_deploy_domain"
)
VECTORS = _unit.VECTORS

LIB = SCRIPTS_DIR / "lib.sh"
FIXTURES = Path(__file__).parent / "fixtures"
REFUSED = (
    ({"DNS_LABEL": None}, "DNS_LABEL is missing"),
    ({"DNS_LABEL": "Wiki"}, "DNS_LABEL is malformed"),
    ({"DNS_LABEL": "wiki.evil.net"}, "DNS_LABEL is malformed"),
    ({"DNS_LABEL": "-wiki"}, "DNS_LABEL is malformed"),
    ({"DNS_LABEL": "a" * 64}, "DNS_LABEL is malformed"),
    ({"WORKSPACE_DNS_ZONE": None}, "WORKSPACE_DNS_ZONE is missing"),
    ({"WORKSPACE_DNS_ZONE": "evil.net/x"}, "WORKSPACE_DNS_ZONE is malformed"),
    ({"WORKSPACE": "ws-x"}, "WORKSPACE is malformed"),
)


def deploy_domain(**env):
    """Args:
    env: ``DNS_LABEL``, ``WORKSPACE`` and ``WORKSPACE_DNS_ZONE``; None drops one.

    Returns:
        The finished ``deploy_domain`` of ``lib.sh``.
    """
    return subprocess.run(
        ["bash", str(FIXTURES / "deploy" / "domain.sh"), str(LIB)],
        env={
            "PATH": os.environ["PATH"],
            **{key: value for key, value in env.items() if value is not None},
        },
        capture_output=True,
        text=True,
        check=False,
    )


class DeployDomainTests(unittest.TestCase):
    def test_every_vector_builds_its_domain(self):
        for label, workspace, zone, domain in VECTORS:
            with self.subTest(domain=domain):
                run = deploy_domain(
                    DNS_LABEL=label, WORKSPACE=workspace, WORKSPACE_DNS_ZONE=zone
                )
                self.assertEqual((run.returncode, run.stdout), (0, f"{domain}\n"))

    def test_negative_control_a_missing_or_malformed_part_refuses(self):
        label, workspace, zone, _ = VECTORS[0]
        for overrides, message in REFUSED:
            with self.subTest(overrides=overrides):
                run = deploy_domain(
                    **{
                        "DNS_LABEL": label,
                        "WORKSPACE": workspace,
                        "WORKSPACE_DNS_ZONE": zone,
                        **overrides,
                    }
                )
                self.assertEqual((run.returncode, run.stdout), (2, ""))
                self.assertIn(f"lib.sh: {message}", run.stderr)


if __name__ == "__main__":
    unittest.main()
