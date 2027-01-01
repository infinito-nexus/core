# covers: utils/failover/swarm/lab.py
from __future__ import annotations

import unittest
import unittest.mock as mock

from utils.failover.swarm import SwarmLab, shell


class TestIsWriter(unittest.TestCase):
    def test_only_an_answer_of_the_probe_counts(self):
        lab = SwarmLab(
            engine="mariadb", managers=["m1"], spare="w1", network="lab", node_ips={}
        )
        for code, stderr, expected in (
            (0, "", True),
            (1, "", False),
            (2, "", None),
            (4, "", None),
            (1, "Error response from daemon: container m1 is not running", None),
        ):
            with (
                self.subTest(code=code, stderr=stderr),
                mock.patch.object(lab, "_locate", return_value=("m1", "c1")),
                mock.patch.object(
                    shell,
                    "execute",
                    return_value=mock.Mock(returncode=code, stderr=stderr),
                ),
            ):
                self.assertIs(lab.is_writer("mariadb_mariadb-m1"), expected)


class TestStartReplicaSql(unittest.TestCase):
    def _lab(self) -> SwarmLab:
        return SwarmLab(
            engine="mariadb", managers=["m1"], spare="w1", network="lab", node_ips={}
        )

    def test_returns_once_the_sql_thread_runs(self):
        lab = self._lab()
        with (
            mock.patch.object(lab, "_in", side_effect=self._answers(["No", "Yes"])),
            mock.patch.object(shell.time, "sleep"),
        ):
            lab.start_replica_sql("mariadb_m2", timeout_s=30)

    def test_raises_when_the_sql_thread_stays_stopped(self):
        lab = self._lab()
        with (
            mock.patch.object(lab, "_in", side_effect=self._answers(["No"] * 50)),
            mock.patch.object(shell.time, "sleep"),
            mock.patch.object(shell.time, "monotonic", side_effect=[0, 0, 60]),
            self.assertRaisesRegex(RuntimeError, "left the SQL thread stopped"),
        ):
            lab.start_replica_sql("mariadb_m2", timeout_s=30)

    @staticmethod
    def _answers(states: list[str]):
        """Alternate START SLAVE replies and SHOW SLAVE STATUS replies."""
        replies = []
        for state in states:
            replies.append(mock.Mock(returncode=0, stdout="", stderr=""))
            replies.append(
                mock.Mock(
                    returncode=0, stdout=f"Slave_SQL_Running: {state}\n", stderr=""
                )
            )
        return replies


if __name__ == "__main__":
    unittest.main()
