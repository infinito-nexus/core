from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT
from .test_kv_handoff import _playbook, _stage

KV_TASKS = PROJECT_ROOT / "roles/web-app-openbao/tasks/utils/kv.yml"
KV_SCRIPT = PROJECT_ROOT / "roles/web-app-openbao/files/shell/kv.sh"
KV_COMPARE = PROJECT_ROOT / "roles/web-app-openbao/files/python/kv_compare.py"
FIXTURES = Path(__file__).parent / "fixtures"
FAKE_BAO = FIXTURES / "kv_bao.sh"
HELD = {"token_id": "t-1", "secret": "s-held-5c2e"}
NEW = {"token_id": "t-1", "secret": "s-new-91ab"}
STUBS = {
    "bao": FAKE_BAO,
    "container": FIXTURES / "container_exec.sh",
    "resolve-container-id": FIXTURES / "resolve-container-id.sh",
}


class TestKvRead(unittest.TestCase):
    def read(self, answer: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as scratch:
            (Path(scratch) / "bao").symlink_to(FAKE_BAO)
            return subprocess.run(
                [
                    "sh",
                    "-c",
                    read_text(str(KV_SCRIPT)),
                    "openbao-kv",
                    "read",
                    "tenant",
                    "ws/ssh",
                ],
                input='{"role_id": "r", "secret_id": "s"}\n',
                capture_output=True,
                check=False,
                env={
                    **os.environ,
                    "PATH": f"{scratch}{os.pathsep}{os.environ['PATH']}",
                    "FAKE_KV": answer,
                    "FAKE_BAO_CALLS": str(Path(scratch) / "calls"),
                },
                text=True,
                timeout=60,
            )

    def test_held_key_prints_its_json(self) -> None:
        result = self.read("held")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["data"]["data"], HELD)

    def test_missing_key_prints_nothing(self) -> None:
        result = self.read("missing")
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_any_other_read_error_fails_the_read(self) -> None:
        for answer, reason in (
            ("sealed", "Vault is sealed"),
            ("denied", "permission denied"),
        ):
            with self.subTest(answer=answer):
                result = self.read(answer)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertEqual(result.stdout, "")


def compare(want: dict, answer: str) -> dict:
    """
    Args:
        want: the wanted fields of the key.
        answer: what ``bao kv get -format=json`` printed for it, empty for no version.

    Returns:
        The verdict the program printed.
    """
    result = subprocess.run(
        [sys.executable, "-c", read_text(str(KV_COMPARE))],
        input=f"{json.dumps(want)}\n{answer}",
        capture_output=True,
        check=True,
        text=True,
        timeout=60,
    )
    return json.loads(result.stdout)


class TestKvCompare(unittest.TestCase):
    def test_the_held_fields_match_the_wanted_ones(self) -> None:
        answer = json.dumps({"data": {"data": HELD}})
        self.assertEqual(compare(HELD, answer), {"held": True, "same": True})

    def test_other_held_fields_differ(self) -> None:
        answer = json.dumps({"data": {"data": {**HELD, "secret": "s-new-91ab"}}})
        self.assertEqual(compare(HELD, answer), {"held": True, "same": False})

    def test_a_key_without_a_version_holds_nothing(self) -> None:
        self.assertEqual(compare(HELD, ""), {"held": False, "same": False})
        self.assertEqual(compare({}, "\n"), {"held": False, "same": True})

    def test_a_deleted_version_without_data_holds_nothing(self) -> None:
        answer = json.dumps({"data": {"data": None}})
        self.assertEqual(compare(HELD, answer), {"held": False, "same": False})


@unittest.skipUnless(_playbook(), "ansible-playbook is required")
class TestKvCall(unittest.TestCase):
    def call(
        self, state: str, data: dict, answer: str
    ) -> tuple[subprocess.CompletedProcess[str], list[str], object]:
        """
        Args:
            state: openbao_kv_state of the call.
            data: openbao_kv_data of the call.
            answer: what the fake OpenBao holds, held or missing.

        Returns:
            The finished verbose, unmasked run, the bao subcommands it made and the
            openbao_kv_current it left.
        """
        with tempfile.TemporaryDirectory() as scratch:
            workdir = Path(scratch)
            stub_bin = _stage(workdir, {"web-app-openbao": ["bao"]}, STUBS)
            (workdir / "extra.json").write_text(
                json.dumps(
                    {
                        "MASK_CREDENTIALS_IN_LOGS": False,
                        "DEPLOYMENT_MODE": "compose",
                        "BIN_RESOLVE_CONTAINER_ID": str(
                            stub_bin / "resolve-container-id"
                        ),
                        "openbao_kv_login": {"role_id": "role", "secret_id": "secret"},
                        "openbao_kv_state": state,
                        "openbao_kv_mount": "tenant",
                        "openbao_kv_path": "ws-x-provision/proxmox",
                        "openbao_kv_data": data,
                    }
                ),
                encoding="utf-8",
            )
            current = workdir / "current.json"
            dump_yaml(
                workdir / "play.yml",
                [
                    {
                        "hosts": "all",
                        "gather_facts": False,
                        "tasks": [
                            {"ansible.builtin.include_tasks": str(KV_TASKS)},
                            {
                                "ansible.builtin.copy": {
                                    "content": "{{ openbao_kv_current | default(None) | to_json }}",
                                    "dest": str(current),
                                    "mode": "0600",
                                },
                                "changed_when": False,
                            },
                        ],
                    }
                ],
            )
            calls = workdir / "calls"
            result = subprocess.run(
                [
                    _playbook(),
                    "-v",
                    "-i",
                    str(workdir / "inventory.yml"),
                    "-e",
                    f"@{workdir / 'extra.json'}",
                    str(workdir / "play.yml"),
                ],
                cwd=str(PROJECT_ROOT),
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_LOCAL_TEMP": str(workdir / "ansible-local"),
                    "ANSIBLE_REMOTE_TEMP": str(workdir / "ansible-remote"),
                    "ANSIBLE_NOCOLOR": "1",
                    "PYTHONPATH": str(PROJECT_ROOT),
                    "PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}",
                    "FAKE_KV": answer,
                    "FAKE_BAO_CALLS": str(calls),
                },
                capture_output=True,
                text=True,
                check=False,
                timeout=300,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            made = read_text(str(calls)).splitlines() if calls.exists() else []
            left = json.loads(read_text(str(current)))
        return result, [line for line in made if line.startswith("kv ")], left

    def changed(self, result: subprocess.CompletedProcess[str]) -> int:
        return int(re.search(r"\bchanged=(\d+)", result.stdout).group(1))

    def assert_held_secret_hidden(
        self, result: subprocess.CompletedProcess[str]
    ) -> None:
        self.assertNotIn(HELD["secret"], result.stdout + result.stderr)

    def test_present_with_the_held_fields_writes_nothing(self) -> None:
        result, calls, _ = self.call("present", HELD, "held")
        self.assertEqual(calls, ["kv get"])
        self.assertEqual(self.changed(result), 0)

    def test_present_with_other_fields_writes_and_keeps_the_held_ones_out_of_the_log(
        self,
    ) -> None:
        result, calls, _ = self.call("present", NEW, "held")
        self.assertEqual(calls, ["kv get", "kv put"])
        self.assertEqual(self.changed(result), 1)
        self.assert_held_secret_hidden(result)

    def test_present_on_a_missing_key_writes(self) -> None:
        result, calls, _ = self.call("present", NEW, "missing")
        self.assertEqual(calls, ["kv get", "kv put"])
        self.assertEqual(self.changed(result), 1)

    def test_absent_deletes_a_held_key_and_keeps_its_fields_out_of_the_log(
        self,
    ) -> None:
        result, calls, _ = self.call("absent", {}, "held")
        self.assertEqual(calls, ["kv get", "kv metadata"])
        self.assertEqual(self.changed(result), 1)
        self.assert_held_secret_hidden(result)

    def test_absent_on_a_missing_key_reports_no_change(self) -> None:
        result, calls, _ = self.call("absent", {}, "missing")
        self.assertEqual(calls, ["kv get", "kv metadata"])
        self.assertEqual(self.changed(result), 0)

    def test_read_hands_the_held_fields_to_the_caller(self) -> None:
        _, calls, current = self.call("read", {}, "held")
        self.assertEqual(calls, ["kv get"])
        self.assertEqual(current, HELD)


if __name__ == "__main__":
    unittest.main()
