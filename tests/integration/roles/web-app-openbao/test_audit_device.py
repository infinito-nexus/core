from __future__ import annotations

import importlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-openbao.test_audit_device"
)
PROBE_VALUE = _unit.PROBE_VALUE
ROLE_DIR = _unit.ROLE_DIR
audit_line = _unit.audit_line
check_task = _unit.check_task
fails = _unit.fails
hashed = _unit.hashed
jinja_env = _unit.jinja_env
role_vars = _unit.role_vars
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "container_logs.sh"


def run_log_check(register: str, log_lines: list[str]) -> dict[str, Any]:
    """Run a log check's shell command against a container log of given lines.

    Args:
        register: the registered name of the check.
        log_lines: the lines ``container logs`` prints.

    Returns:
        What the check registers: ``stdout`` and ``rc``.
    """
    values = role_vars()
    command = (
        jinja_env()
        .from_string(check_task(register)["ansible.builtin.shell"])
        .render(
            OPENBAO_LOCAL_CID="openbao-cid",
            OPENBAO_KV_MOUNT=values["OPENBAO_KV_MOUNT"],
            OPENBAO_AUDIT_PROBE=values["OPENBAO_AUDIT_PROBE"],
            openbao_audit_probe={"stdout": PROBE_VALUE + "\n"},
        )
    )
    with tempfile.TemporaryDirectory() as scratch:
        Path(scratch, "container").symlink_to(FAKE_CONTAINER)
        log = Path(scratch, "container.log")
        log.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        completed = subprocess.run(
            ["sh", "-c", command],
            capture_output=True,
            check=False,
            env={
                **os.environ,
                "PATH": f"{scratch}{os.pathsep}{os.environ['PATH']}",
                "OPENBAO_FAKE_LOG": str(log),
            },
            text=True,
            timeout=30,
        )
    return {"stdout": completed.stdout, "rc": completed.returncode}


class TestTheProbeReadIsAudited(unittest.TestCase):
    def test_an_audited_probe_read_passes(self) -> None:
        result = run_log_check(
            "openbao_audit_entries", [audit_line(hashed(PROBE_VALUE))]
        )
        self.assertFalse(fails("openbao_audit_entries", result))

    def test_a_log_without_the_probe_read_fails_the_deploy(self) -> None:
        result = run_log_check(
            "openbao_audit_entries",
            ['{"@level":"info","@message":"core: vault is unsealed"}'],
        )
        self.assertTrue(fails("openbao_audit_entries", result))

    def test_a_read_of_another_path_fails_the_deploy(self) -> None:
        line = audit_line(hashed(PROBE_VALUE), path="infinito/data/other")
        result = run_log_check("openbao_audit_entries", [line])
        self.assertTrue(fails("openbao_audit_entries", result))


class TestThePlaintextLeakCheck(unittest.TestCase):
    def test_a_log_holding_only_the_hmac_passes(self) -> None:
        result = run_log_check("openbao_audit_leak", [audit_line(hashed(PROBE_VALUE))])
        self.assertFalse(fails("openbao_audit_leak", result))

    def test_a_plaintext_probe_value_fails_the_deploy(self) -> None:
        result = run_log_check("openbao_audit_leak", [audit_line(PROBE_VALUE)])
        self.assertTrue(fails("openbao_audit_leak", result))


if __name__ == "__main__":
    unittest.main()
