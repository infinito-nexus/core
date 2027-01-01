from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from typing import Any

from utils.cache.yaml import load_yaml_any

from ._shell_environ import without_login
from .test_audit_device import FAKE_CONTAINER, ROLE_DIR, hashed, jinja_env, role_vars

PROBE_PATH = "ws-audit-probe/1730000000-4242"
PROBE_VALUE = "store-audit-0123456789abcdef0123456789abcdef"
FAKE_BAO = Path(__file__).parent / "fixtures" / "bao" / "store_audit.sh"


def tasks() -> list[dict[str, Any]]:
    return load_yaml_any(str(ROLE_DIR / "tasks/07_workspaces.yml"))


def check_task(register: str) -> dict[str, Any]:
    return next(task for task in tasks() if task.get("register") == register)


def audit_line(**overrides: Any) -> str:
    """
    Args:
        overrides: replacements of the entry's ``auth`` or ``request`` objects.

    Returns:
        One audit response entry of the probe write, as OpenBao writes it.
    """
    entry = {
        "time": "2026-11-14T10:00:00.123456Z",
        "type": "response",
        "auth": {
            "display_name": "approle",
            "policies": ["store"],
            "metadata": {"role_name": role_vars()["OPENBAO_STORE_APPROLE"]},
        },
        "request": {
            "operation": "create",
            "path": f"{role_vars()['OPENBAO_TENANT_MOUNT']}/data/{PROBE_PATH}",
            "data": {"data": {"value": hashed(PROBE_VALUE)}},
        },
        **overrides,
    }
    return json.dumps(entry, separators=(",", ":"))


def run_check(register: str, log_lines: list[str]) -> dict[str, Any]:
    """
    Args:
        register: the registered name of the check.
        log_lines: the lines ``container logs`` prints.

    Returns:
        What the check registers, ``stdout`` and ``rc``.
    """
    values = role_vars()
    command = (
        jinja_env()
        .from_string(check_task(register)["ansible.builtin.shell"])
        .render(
            OPENBAO_LOCAL_CID="openbao-cid",
            OPENBAO_TENANT_MOUNT=values["OPENBAO_TENANT_MOUNT"],
            OPENBAO_STORE_APPROLE=values["OPENBAO_STORE_APPROLE"],
            openbao_store_audit_probe={"stdout": f"{PROBE_PATH} {PROBE_VALUE}\n"},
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


def fails(register: str, result: dict[str, Any]) -> bool:
    expression = jinja_env().compile_expression(check_task(register)["failed_when"])
    return bool(expression(**{register: result}))


class TestTheStoreWriteIsAudited(unittest.TestCase):
    def test_one_store_write_under_the_store_role_passes(self) -> None:
        result = run_check("openbao_store_audit_entries", [audit_line()])
        self.assertFalse(fails("openbao_store_audit_entries", result))

    def test_control_a_missing_write_fails(self) -> None:
        result = run_check("openbao_store_audit_entries", ['{"@message":"unsealed"}'])
        self.assertTrue(fails("openbao_store_audit_entries", result))

    def test_control_a_doubled_write_fails(self) -> None:
        result = run_check("openbao_store_audit_entries", [audit_line(), audit_line()])
        self.assertTrue(fails("openbao_store_audit_entries", result))

    def test_control_a_write_of_another_role_fails(self) -> None:
        auth = {"display_name": "approle", "metadata": {"role_name": "ansible"}}
        result = run_check("openbao_store_audit_entries", [audit_line(auth=auth)])
        self.assertTrue(fails("openbao_store_audit_entries", result))

    def test_control_a_read_instead_of_a_write_fails(self) -> None:
        request = {
            "operation": "read",
            "path": f"{role_vars()['OPENBAO_TENANT_MOUNT']}/data/{PROBE_PATH}",
        }
        result = run_check("openbao_store_audit_entries", [audit_line(request=request)])
        self.assertTrue(fails("openbao_store_audit_entries", result))


class TestTheStoreWriteLeaksNoValue(unittest.TestCase):
    def test_a_log_with_the_hmac_only_passes(self) -> None:
        result = run_check("openbao_store_audit_leak", [audit_line()])
        self.assertFalse(fails("openbao_store_audit_leak", result))

    def test_control_a_plaintext_value_fails(self) -> None:
        request = {
            "operation": "create",
            "path": f"{role_vars()['OPENBAO_TENANT_MOUNT']}/data/{PROBE_PATH}",
            "data": {"data": {"value": PROBE_VALUE}},
        }
        result = run_check("openbao_store_audit_leak", [audit_line(request=request)])
        self.assertTrue(fails("openbao_store_audit_leak", result))


REVOKE = "|token revoke -accessor tok-acc-1"
DESTROY = "|write -f auth/approle/role/store/secret-id-accessor/destroy"


class TestTheProbeScript(unittest.TestCase):
    def run_probe(
        self, fail: str = ""
    ) -> tuple[subprocess.CompletedProcess[str], list[str], str]:
        """
        Args:
            fail: the start of the ``<token>|<bao argv>`` call the fake bao fails, none when empty.

        Returns:
            The finished probe, the bao calls it made and what its login read on stdin.
        """
        script = ROLE_DIR / "files/shell/store-audit-probe.sh"
        with tempfile.TemporaryDirectory() as scratch:
            Path(scratch, "bao").symlink_to(FAKE_BAO)
            calls = Path(scratch, "calls")
            stdin = Path(scratch, "stdin")
            completed = subprocess.run(
                ["sh", str(script), "store", "tenant"],
                capture_output=True,
                check=False,
                env={
                    **without_login(),
                    "PATH": f"{scratch}{os.pathsep}{os.environ['PATH']}",
                    "BAO_FAKE_CALLS": str(calls),
                    "BAO_FAKE_STDIN": str(stdin),
                    "BAO_FAKE_FAIL": fail,
                },
                text=True,
                timeout=30,
            )
            made = calls.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
            if not stdin.exists():
                return completed, made.splitlines(), ""
            read = stdin.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
            return completed, made.splitlines(), read

    def test_the_probe_writes_erases_and_prints_path_and_value(self) -> None:
        completed, calls, _ = self.run_probe()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        path, value = completed.stdout.split()
        self.assertTrue(path.startswith("ws-audit-probe/"))
        self.assertIn(f"store-token|kv put -mount=tenant {path} value={value}", calls)
        self.assertIn(f"store-token|kv metadata delete -mount=tenant {path}", calls)

    def test_the_deploy_token_revokes_the_store_token_the_store_policy_cannot(
        self,
    ) -> None:
        completed, calls, _ = self.run_probe()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        revokes = [line for line in calls if "token revoke" in line]
        self.assertEqual(revokes, [REVOKE])

    def test_a_login_of_the_developers_shell_stays_out(self) -> None:
        with unittest.mock.patch.dict(
            os.environ, {"BAO_TOKEN": "developer-login-4d2b"}
        ):
            completed, calls, _ = self.run_probe()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            {line.partition("|")[0] for line in calls}, {"", "store-token"}
        )

    def test_role_id_and_secret_id_reach_the_login_on_stdin_only(self) -> None:
        completed, calls, stdin = self.run_probe()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(stdin), {"role_id": "rid-1", "secret_id": "sid-1"})
        for credential in ("rid-1", "sid-1"):
            self.assertFalse([line for line in calls if credential in line])
            self.assertNotIn(credential, completed.stdout + completed.stderr)

    def test_a_failed_write_revokes_the_store_token_and_erases_the_key(self) -> None:
        completed, calls, _ = self.run_probe(fail="store-token|kv put")
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "")
        erases = [line for line in calls if line.startswith("|kv metadata delete")]
        self.assertEqual(len(erases), 1, calls)
        self.assertEqual(calls[-1], REVOKE)

    def test_a_failed_erase_revokes_the_store_token_and_erases_the_key(self) -> None:
        completed, calls, _ = self.run_probe(fail="store-token|kv metadata delete")
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "")
        self.assertTrue(calls[-2].startswith("|kv metadata delete -mount=tenant "))
        self.assertEqual(calls[-1], REVOKE)

    def test_a_failed_revoke_fails_the_probe(self) -> None:
        completed, calls, _ = self.run_probe(fail=REVOKE)
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(calls[-1], REVOKE)

    def test_a_failed_login_destroys_the_unused_secret_id(self) -> None:
        completed, calls, _ = self.run_probe(
            fail="|write -format=json auth/approle/login"
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertTrue(calls[-1].startswith(DESTROY), calls)
        self.assertFalse([line for line in calls if "token revoke" in line])


if __name__ == "__main__":
    unittest.main()
