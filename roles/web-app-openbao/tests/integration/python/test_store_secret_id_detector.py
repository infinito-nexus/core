from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from utils.cache.yaml import load_yaml_any

from .test_audit_device import ROLE_DIR, jinja_env, role_vars
from .test_store_write_audit import check_task

REGISTER = "openbao_store_secret_ids"
FIXTURES = Path(__file__).parent / "fixtures"
NO_VALUE = "No value found at auth/approle/role/store/secret-id/\n"


def accessors(count: int) -> str:
    """Args:
        count: how many SecretID accessors the store AppRole holds.

    Returns:
        What ``bao list -format=json`` prints for them.
    """
    return json.dumps([f"acc-{index}" for index in range(count)], indent=2) + "\n"


def run_count(reply: str, rc: int = 0) -> tuple[dict[str, Any], list[str]]:
    """Args:
        reply: what the fake ``bao`` prints.
        rc: the exit status of the fake ``bao``.

    Returns:
        What the count task registers, ``stdout`` and ``rc``, and the bao calls.
    """
    values = role_vars()
    command = (
        jinja_env()
        .from_string(check_task(REGISTER)["ansible.builtin.shell"])
        .render(
            OPENBAO_LOCAL_CID="openbao-cid",
            OPENBAO_STORE_APPROLE=values["OPENBAO_STORE_APPROLE"],
        )
    )
    with tempfile.TemporaryDirectory() as scratch:
        Path(scratch, "container").symlink_to(FIXTURES / "container_exec.sh")
        Path(scratch, "bao").symlink_to(FIXTURES / "bao" / "list.sh")
        Path(scratch, "reply").write_text(reply, encoding="utf-8")
        calls = Path(scratch, "calls")
        completed = subprocess.run(
            ["sh", "-c", command],
            capture_output=True,
            check=False,
            env={
                **os.environ,
                "PATH": f"{scratch}{os.pathsep}{os.environ['PATH']}",
                "BAO_FAKE_CALLS": str(calls),
                "BAO_FAKE_REPLY": str(Path(scratch, "reply")),
                "BAO_FAKE_RC": str(rc),
            },
            text=True,
            timeout=30,
        )
        made = calls.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
    return {"stdout": completed.stdout, "rc": completed.returncode}, made.splitlines()


def count_fails(result: dict[str, Any]) -> bool:
    expression = jinja_env().compile_expression(check_task(REGISTER)["failed_when"])
    return bool(expression(**{REGISTER: result}))


def limit_task() -> dict[str, Any]:
    return next(
        task["ansible.builtin.assert"]
        for task in load_yaml_any(str(ROLE_DIR / "tasks/01_init.yml"))
        if REGISTER in str(task.get("ansible.builtin.assert", {}).get("that", ""))
    )


def over_limit(result: dict[str, Any]) -> str | None:
    """Args:
        result: what the count task registered.

    Returns:
        The rendered failure message when the assert fails, else None.
    """
    values = {
        REGISTER: result,
        "OPENBAO_STORE_SECRET_ID_LIMIT": role_vars()["OPENBAO_STORE_SECRET_ID_LIMIT"],
        "OPENBAO_STORE_APPROLE": role_vars()["OPENBAO_STORE_APPROLE"],
    }
    task = limit_task()
    if all(
        jinja_env().compile_expression(condition)(**values)
        for condition in task["that"]
    ):
        return None
    return jinja_env().from_string(task["fail_msg"]).render(**values)


class TestTheStoreSecretIdDetector(unittest.TestCase):
    def test_the_seeded_secret_id_alone_passes(self) -> None:
        result, calls = run_count(accessors(1))
        self.assertFalse(count_fails(result), result)
        self.assertIsNone(over_limit(result))
        self.assertEqual(calls, ["list -format=json auth/approle/role/store/secret-id"])

    def test_control_one_more_secret_id_than_the_limit_fails(self) -> None:
        extra = role_vars()["OPENBAO_STORE_SECRET_ID_LIMIT"] + 1
        result, _ = run_count(accessors(extra))
        self.assertFalse(count_fails(result), result)
        self.assertIsNotNone(over_limit(result))

    def test_control_a_failed_list_fails(self) -> None:
        for reply in (NO_VALUE, "{}\n", accessors(1)):
            with self.subTest(reply=reply):
                result, _ = run_count(reply, rc=2)
                self.assertTrue(count_fails(result), result)

    def test_control_an_empty_list_fails(self) -> None:
        result, _ = run_count("[]\n")
        self.assertTrue(count_fails(result), result)


if __name__ == "__main__":
    unittest.main()
