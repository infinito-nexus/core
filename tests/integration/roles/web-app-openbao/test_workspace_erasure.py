from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT
from ._fake_bao import install, read_state, run, write_state

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
SCRIPT = ROLE_DIR / "files/shell/erase-tree.sh"
A = "ws-0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
B = "ws-9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f"
SEEDED = {
    "tenant": {
        f"{A}/ssh": ["v1", "v2", "v3"],
        f"{A}/apps/nextcloud/admin": ["v1"],
        f"{A}/apps/nextcloud/db": ["v1", "v2"],
        f"{A}-provision/dns": ["v1"],
        f"{B}/ssh": ["v1"],
        f"{B}-provision/dns": ["v1", "v2"],
    },
    "platform": {"store/hostkeys/" + A + "/host/22": ["v1"]},
}


def erase(scratch: Path, prefix: str, **env: str) -> Any:
    return run(
        ["sh", str(SCRIPT), "tenant", prefix],
        {**install(scratch), **env},
    )


class TestDestroyErasesTheWorkspaceSecrets(unittest.TestCase):
    def setUp(self) -> None:
        self._scratch = tempfile.TemporaryDirectory()
        self.scratch = Path(self._scratch.name)
        install(self.scratch)
        write_state(self.scratch, SEEDED)

    def tearDown(self) -> None:
        self._scratch.cleanup()

    def test_destroy_erases_every_version_below_both_prefixes(self) -> None:
        for prefix in (f"{A}/", f"{A}-provision/"):
            completed = erase(self.scratch, prefix)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("OPENBAO_CHANGED", completed.stdout)
        remaining = read_state(self.scratch)["kv"]["tenant"]
        self.assertEqual(
            remaining,
            {f"{B}/ssh": ["v1"], f"{B}-provision/dns": ["v1", "v2"]},
        )

    def test_every_key_goes_through_its_metadata(self) -> None:
        erase(self.scratch, f"{A}/")
        self.assertEqual(
            sorted(read_state(self.scratch)["deleted"]),
            sorted(
                f"tenant/{key}" for key in SEEDED["tenant"] if key.startswith(f"{A}/")
            ),
        )

    def test_the_prefix_of_one_workspace_never_reaches_a_longer_id(self) -> None:
        erase(self.scratch, f"{A}/")
        self.assertIn(f"{A}-provision/dns", read_state(self.scratch)["kv"]["tenant"])

    def test_an_erased_workspace_erases_again_without_change(self) -> None:
        erase(self.scratch, f"{A}/")
        completed = erase(self.scratch, f"{A}/")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertNotIn("OPENBAO_CHANGED", completed.stdout)

    def test_a_refused_listing_fails_the_destroy(self) -> None:
        completed = erase(self.scratch, f"{A}/", FAKE_BAO_DENY="1")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(f"{A}/ssh", read_state(self.scratch)["kv"]["tenant"])

    def test_a_prefix_without_its_slash_is_refused(self) -> None:
        completed = erase(self.scratch, A)
        self.assertEqual(completed.returncode, 64)
        self.assertEqual(read_state(self.scratch)["deleted"], [])

    def test_destroy_erases_the_monitoring_tree_with_its_tombstones_and_hosts(
        self,
    ) -> None:
        write_state(
            self.scratch,
            {
                "monitoring": {
                    f"{A}/released/203.0.113.10": ["v1"],
                    f"{A}/federation/203.0.113.10": ["v1"],
                    f"{A}/labels/wiki": ["v1"],
                    f"{B}/released/203.0.113.11": ["v1"],
                },
                "platform": {
                    f"monitoring/federation/{A}/203.0.113.10": ["v1"],
                    f"monitoring/federation/{B}/203.0.113.11": ["v1"],
                    f"monitoring/inventory/{A}/hosts/203.0.113.10": ["v1"],
                    f"monitoring/inventory/{B}/hosts/203.0.113.11": ["v1"],
                    f"monitoring/inventory/{A}": ["v1"],
                },
            },
        )
        task = next(
            task
            for task in load_yaml_any(str(ROLE_DIR / "tasks/workspace/destroy.yml"))
            if task.get("register") == "openbao_workspace_monitoring_erase"
        )
        self.assertEqual(
            task["args"]["stdin"], "{{ lookup('file', 'shell/erase-tree.sh') }}"
        )
        self.assertIn(
            "{{ item.mount | quote }} {{ item.prefix | quote }}",
            task["ansible.builtin.shell"],
        )
        variables = {
            "OPENBAO_MONITORING_MOUNT": "monitoring",
            "OPENBAO_PLATFORM_MOUNT": "platform",
            "OPENBAO_MONITORING_PREFIX": "monitoring",
            "WORKSPACE": A.removeprefix("ws-"),
        }
        environment = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        for item in task["loop"]:
            mount, prefix = (
                environment.from_string(item[name]).render(variables)
                for name in ("mount", "prefix")
            )
            completed = run(["sh", str(SCRIPT), mount, prefix], install(self.scratch))
            self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            read_state(self.scratch)["kv"],
            {
                "monitoring": {f"{B}/released/203.0.113.11": ["v1"]},
                "platform": {
                    f"monitoring/federation/{B}/203.0.113.11": ["v1"],
                    f"monitoring/inventory/{B}/hosts/203.0.113.11": ["v1"],
                    f"monitoring/inventory/{A}": ["v1"],
                },
            },
        )

    def test_no_secret_value_reaches_the_output(self) -> None:
        completed = erase(self.scratch, f"{A}/")
        for version in ("v1", "v2", "v3"):
            self.assertNotIn(version, completed.stdout + completed.stderr)


if __name__ == "__main__":
    unittest.main()
