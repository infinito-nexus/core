# covers: roles/svc-db-*/** roles/svc-dcs-etcd/**
"""The member that has to lead first is the first one a deploy moves."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils import PROJECT_ROOT
from utils.cache.files import read_text

SWARM = Path(__file__).with_name("fixtures") / "swarm_services.sh"
ORDER = PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/swarm/db_ha_rolling_order.yml"
ENGINE = "svc-db-postgres"
MEMBERS = ["postgres-a", "postgres-b", "postgres-c"]


def _order(changed: list[str], primary: str, lead: str | None) -> dict[str, Any]:
    """Args:
        changed: members the stack deploy would restart.
        primary: member that is primary now, empty while none answers.
        lead: member that has to move before every other one; None when no engine asked for one.

    Returns:
        The run, with the order it leaves behind in ``order``.
    """
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        run = play_with_fake_container(
            base,
            SWARM,
            [
                {
                    "ansible.builtin.set_fact": {
                        "DB_HA_ROLL_LEAD": {} if lead is None else {ENGINE: lead}
                    }
                },
                {"ansible.builtin.include_tasks": str(ORDER)},
                {
                    "ansible.builtin.copy": {
                        "content": "{{ [_roll_first, _roll_primary, DB_HA_ROLL_LEAD] | to_json }}",
                        "dest": str(base / "order"),
                        "mode": "0600",
                    }
                },
            ],
            {
                "application_id": ENGINE,
                "ansible_become": False,
                "_roll_stack": "postgres",
                "_roll_changed": changed,
                "_roll_has_primary": True,
                "DB_HA_ROLL_PRIMARY_INSTANCE": primary,
            },
        )
        order = base / "order"
        answer = json.loads(read_text(str(order))) if order.is_file() else None
    return {**run, "order": answer}


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRollingOrder(unittest.TestCase):
    def _assert_order(self, first: list[str], last: str, **state: Any) -> None:
        run = _order(**state)
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual([first, last, {ENGINE: ""}], run["order"])

    def test_the_primary_moves_last(self) -> None:
        self._assert_order(
            ["postgres-a", "postgres-c"],
            "postgres-b",
            changed=MEMBERS,
            primary="postgres-b",
            lead=None,
        )

    def test_the_member_with_the_newest_data_moves_first(self) -> None:
        self._assert_order(
            ["postgres-c", "postgres-a", "postgres-b"],
            "",
            changed=MEMBERS,
            primary="",
            lead="postgres-c",
        )

    def test_nobody_hands_over_before_the_newest_data_leads(self) -> None:
        self._assert_order(
            ["postgres-b", "postgres-a", "postgres-c"],
            "",
            changed=MEMBERS,
            primary="postgres-b",
            lead="postgres-b",
        )

    def test_a_deploy_that_leaves_the_newest_data_shut_out_moves_nobody(self) -> None:
        run = _order(changed=["postgres-a"], primary="", lead="postgres-c")
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("an older copy would lead", run["output"])
        self.assertIsNone(run["order"])


if __name__ == "__main__":
    unittest.main()
