from __future__ import annotations

import importlib
import os
import re
import subprocess
import unittest

from ._script_shims import SCRIPTS_DIR

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files.test_deploy_domain"
)
VECTORS = _unit.VECTORS

LIB = SCRIPTS_DIR / "lib.sh"
CALLERS = ("deploy.sh", "host.sh", "monitoring.sh")
CALL = re.compile(r'(\bdomain="|DOMAIN_PRIMARY=)\$\(deploy_domain\)"')
BUILT = re.compile(r"\.ws-\$\{?WORKSPACE\b")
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
        ["bash", "-c", 'SCRIPT=lib.sh; source "$1"; deploy_domain', "_", str(LIB)],
        env={
            "PATH": os.environ["PATH"],
            **{key: value for key, value in env.items() if value is not None},
        },
        capture_output=True,
        text=True,
        check=False,
    )


def parsed(script):
    """Args:
    script: a shell script of the repository template.

    Returns:
        The commands bash parses from it, printed back by bash without its
        comments, as the body of a function bash defines from the script
        and never runs.
    """
    return subprocess.run(
        [
            "bash",
            "-c",
            'eval "parsed() {\n$(<"$1")\n}"\ndeclare -f parsed',
            "_",
            str(script),
        ],
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    ).stdout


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

    def test_deploy_update_and_monitoring_take_it_from_lib_sh(self):
        for script in CALLERS:
            with self.subTest(script=script):
                self.assertRegex(parsed(SCRIPTS_DIR / script), CALL)
        builders = [
            path.name
            for path in sorted(SCRIPTS_DIR.glob("*.sh"))
            if path != LIB and BUILT.search(parsed(path))
        ]
        self.assertEqual(builders, [])


if __name__ == "__main__":
    unittest.main()
