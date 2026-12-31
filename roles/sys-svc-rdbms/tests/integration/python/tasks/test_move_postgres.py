from __future__ import annotations

import shutil
import unittest
from typing import Any

from tests.utils.role.play import PLAYBOOK

from ._dedicated import SERVICE, SETTING, STARTED, DedicatedCase, write_cluster

READING = {"volume inspect", "ps --quiet", "image inspect"}
READING_SWARM = {
    "volume inspect",
    "info --format",
    "node ls",
    "service inspect",
    "service ps",
}


def _verbs(run: dict[str, Any]) -> list[str]:
    """Args:
        run: a deploy.

    Returns:
        The first two words of every container call in their order.
    """
    return [" ".join(call[1:3]) for call in run["calls"]]


class MoveCase(DedicatedCase):
    def setUp(self) -> None:
        super().setUp()
        self.data = self.volume(self.nodes[0] if self.nodes else "localhost")
        self.old = write_cluster(self.data, "18", "18/docker")
        self.before = self.base / "before"
        shutil.copytree(self.old, self.before)
        self.answer("running", "")

    def runs(self) -> bool:
        """Returns:
        Whether the old server runs.
        """
        return (self.base / "running").exists()

    def touched(self, run: dict[str, Any]) -> list[str]:
        """Args:
            run: a deploy.

        Returns:
            What it did to the container of the application, in that order.
        """
        return [call[1] for call in run["calls"] if call[-1] == "taiga-database"]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestMoveInCompose(MoveCase, unittest.TestCase):
    def test_without_the_setting_the_data_stays_and_the_report_names_it(self) -> None:
        run = self.deploy(move=False)
        self.assert_starts(run, "18")
        self.assertIn(SETTING, run["output"])
        self.assertLessEqual(set(_verbs(run)), READING)
        self.assertNotIn(STARTED, run["output"])

    def test_the_move_starts_the_new_major_and_keeps_the_old_data(self) -> None:
        run = self.deploy(move=True)
        self.assert_starts(run, "19")
        self.assertIn(STARTED, run["output"])
        self.assertIn(str(self.old), run["output"])
        self.assertEqual(["18/docker", "19/docker"], self.content(self.data))
        self.assert_unchanged(self.old, self.before)

        again = self.deploy(move=True)
        self.assert_starts(again, "19")
        self.assertIn("changed=0", again["output"])
        self.assertLessEqual(set(_verbs(again)), READING)

    def test_images_and_extensions_are_checked_before_the_server_stops(self) -> None:
        verbs = _verbs(self.deploy(move=True))
        stop = verbs.index("stop --time")
        self.assertLess(verbs.index("image inspect"), stop)
        self.assertLess(verbs.index("exec -i"), stop)
        self.assertGreater(verbs.index("run --detach"), stop)

    def test_the_old_major_runs_from_the_variant_of_the_pinned_image(self) -> None:
        self.pinned = "19-alpine"
        run = self.deploy(move=True)
        self.assert_starts(run, "19-alpine")
        self.assertEqual(
            ["postgres:18-alpine", "postgres:19-alpine"],
            [c[-1] for c in run["calls"] if c[1:3] == ["image", "inspect"]],
        )

    def test_a_server_that_opened_the_old_data_again_wins(self) -> None:
        self.assert_starts(self.deploy(move=True), "19")
        self.answer("running", "")
        control = self.old / "global" / "pg_control"
        control.write_text("written after the move", encoding="utf-8")

        run = self.deploy(move=False)
        self.assert_starts(run, "18")
        self.assertIn(STARTED, run["output"])
        self.assertEqual(["18/docker"], self.content(self.data))
        self.assert_starts(self.deploy(move=True), "19")


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestMoveBesideAnotherServer(MoveCase, unittest.TestCase):
    def test_a_container_of_the_new_major_never_starts_on_the_old_data(self) -> None:
        self.assert_starts(self.deploy(move=True), "19")
        self.answer("image", "postgres:19")
        control = self.old / "global" / "pg_control"
        control.write_text("written after the move", encoding="utf-8")

        run = self.deploy(move=False)
        self.assert_starts(run, "18")
        self.assertIn(STARTED, run["output"])
        self.assertNotIn("start", self.touched(run))
        self.assertEqual(["18/docker"], self.content(self.data))

    def test_another_server_on_the_data_stops_the_move(self) -> None:
        self.answer("beside", "taiga-database\nby-hand\n")
        run = self.deploy(move=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("by-hand on localhost uses the data", run["output"])
        self.assertTrue(self.runs())
        self.assertEqual(["18/docker"], self.content(self.data))


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestMoveStopsBeforeAnythingChanges(MoveCase, unittest.TestCase):
    def test_a_missing_extension_stops_before_anything_changes(self) -> None:
        self.answer("extensions/taiga", "plpgsql\nvector\n")
        run = self.deploy(move=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("Database taiga uses vector,", run["output"])
        self.assertIn(SETTING, run["output"])
        self.assertTrue(self.runs())
        self.assertNotIn("stop --time", _verbs(run))
        self.assertEqual(["18/docker"], self.content(self.data))

    def test_a_pinned_major_before_18_stops_before_anything_changes(self) -> None:
        shutil.rmtree(self.data / "18")
        write_cluster(self.data, "16", ".")
        self.answer("image", "postgres:16")
        self.pinned = "17"
        run = self.deploy(move=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("postgres.version pins PostgreSQL 17", run["output"])
        self.assertTrue(self.runs())
        self.assertLessEqual(set(_verbs(run)), READING)
        self.assertEqual([], self.content(self.data))


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestMoveBreaksInAStep(MoveCase, unittest.TestCase):
    def test_a_break_in_any_step_brings_the_old_server_back(self) -> None:
        for step in ("stop --time", "run --detach", "move_major.sh"):
            with self.subTest(step=step):
                self.answer("break", step)
                run = self.deploy(move=True)
                self.assertNotEqual(0, run["rc"], run["output"])
                self.assertIn(f"the stand-in broke '{step}'", run["output"])
                self.assertIn(SETTING, run["output"])
                self.assertTrue(self.runs())
                self.assertEqual(["18/docker"], self.content(self.data))
                self.assert_unchanged(self.old, self.before)


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestDataTouchedDuringTheMove(MoveCase, unittest.TestCase):
    def test_old_data_opened_at_the_end_of_the_move_stops_the_deploy(self) -> None:
        self.answer("opened", str(self.old / "global" / "pg_control"))
        run = self.deploy(move=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertNotIn("moved to PostgreSQL", run["output"])
        self.assertIn(f"{self.old} was opened", run["output"])
        self.assertTrue(self.runs())
        self.assertNotIn("rm", self.touched(run))
        self.assertEqual(["18/docker"], self.content(self.data))

    def test_a_server_that_comes_during_the_move_keeps_the_old_one_down(self) -> None:
        self.answer("opened", str(self.old / "global" / "pg_control"))
        self.answer("late", "by-hand\n")
        run = self.deploy(move=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("by-hand on localhost uses the data", run["output"])
        self.assertFalse(self.runs())

        self.answer("beside", "")
        (self.base / "late").unlink()
        (self.base / "opened").unlink()
        self.assert_starts(self.deploy(move=False), "18")
        self.assertTrue(self.runs())
        self.assertEqual(["18/docker"], self.content(self.data))

    def test_a_link_the_server_leaves_leads_the_move_nowhere(self) -> None:
        foreign = self.base / "foreign"
        foreign.mkdir()
        self.answer("planted", str(foreign))
        run = self.deploy(move=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("docker.moving is not empty", run["output"])
        self.assertEqual([], list(foreign.iterdir()))
        self.assertTrue(self.runs())
        self.assertEqual(["18/docker"], self.content(self.data))
        self.assert_unchanged(self.old, self.before)


class KilledMoveCase(MoveCase):
    def setUp(self) -> None:
        super().setUp()
        write_cluster(self.data, "18", "19/docker.moving/old")
        (self.base / "running").unlink()


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestDeployAfterAKilledMove(KilledMoveCase, unittest.TestCase):
    def test_with_the_setting_off_it_goes_back(self) -> None:
        run = self.deploy(move=False)
        self.assert_starts(run, "18")
        self.assertIn(STARTED, run["output"])
        self.assertTrue(self.runs())
        self.assertEqual(["18/docker"], self.content(self.data))
        self.assert_unchanged(self.old, self.before)

    def test_with_the_setting_on_it_starts_the_move_again(self) -> None:
        self.assert_starts(self.deploy(move=True), "19")
        self.assertEqual(["18/docker", "19/docker"], self.content(self.data))
        self.assert_unchanged(self.old, self.before)

    def test_another_server_on_the_data_stops_the_way_back(self) -> None:
        self.answer("beside", "by-hand\n")
        run = self.deploy(move=False)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertFalse(self.runs())
        self.assertEqual(["18/docker", "19/docker.moving"], self.content(self.data))

    def test_the_copy_stays_until_the_old_server_runs(self) -> None:
        self.answer("break", "start ")
        self.assertNotEqual(0, self.deploy(move=False)["rc"])
        self.assertEqual(["18/docker", "19/docker.moving"], self.content(self.data))

        self.answer("break", "")
        self.assert_starts(self.deploy(move=False), "18")
        self.assertTrue(self.runs())
        self.assertEqual(["18/docker"], self.content(self.data))


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestPinnedDeployAfterAKilledMove(KilledMoveCase, unittest.TestCase):
    def test_a_major_that_cannot_stay_runs_again_before_the_deploy_stops(self) -> None:
        shutil.rmtree(self.data / "18")
        write_cluster(self.data, "17", ".")
        self.answer("image", "postgres:17")
        run = self.deploy(move=False)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("was written by PostgreSQL 17", run["output"])
        self.assertNotIn(f"{SETTING}: false", run["output"])
        self.assertTrue(self.runs())
        self.assertEqual([], self.content(self.data))

    def test_with_the_old_major_pinned_its_server_runs_again(self) -> None:
        self.pinned = "18"
        run = self.deploy(move=False)
        self.assert_starts(run, "18")
        self.assertIn(STARTED, run["output"])
        self.assertNotIn("moved to PostgreSQL", run["output"])
        self.assertTrue(self.runs())
        self.assertNotIn("rm", self.touched(run))
        self.assertEqual(["18/docker"], self.content(self.data))
        self.assert_unchanged(self.old, self.before)

    def test_with_the_new_cluster_in_place_it_only_finishes(self) -> None:
        write_cluster(self.data, "19", "19/docker")
        run = self.deploy(move=True)
        self.assert_starts(run, "19")
        self.assertIn(STARTED, run["output"])
        self.assertFalse(self.runs())
        self.assertNotIn("run --rm", _verbs(run))
        self.assertEqual(["18/docker", "19/docker"], self.content(self.data))


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestMoveInASwarm(MoveCase, unittest.TestCase):
    nodes = ("node-a", "node-b")

    def setUp(self) -> None:
        super().setUp()
        self.swarm("id-a", "postgres:18", {})

    def test_local_data_moves_once_on_its_node_and_stays_there(self) -> None:
        run = self.deploy(move=True)
        self.assert_starts(run, "19", "id-a")
        self.assertEqual(1, _verbs(run).count("run --detach"))
        self.assertEqual({"node-a"}, {c[0] for c in run["calls"] if c[1] == "run"})
        self.assertFalse(self.runs())
        self.assertEqual(["18/docker", "19/docker"], self.content(self.data))
        self.assert_unchanged(self.old, self.before)

    def test_a_service_that_outlives_the_declared_time_is_not_copied(self) -> None:
        self.stop_seconds = "0"
        self.answer("stuck", "")
        run = self.deploy(move=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertNotIn("run --detach", _verbs(run))
        waits = [c for c in run["calls"] if c[1:4] == ["service", "ps", "--format"]]
        self.assertEqual(2, len(waits), "one look and the one retry")
        self.assertEqual(2, _verbs(run).count("service update"))
        self.assertEqual(["18/docker"], self.content(self.data))
        self.assert_unchanged(self.old, self.before)

    def test_a_break_on_a_full_disk_scales_the_service_up_again(self) -> None:
        self.answer("full", "")
        self.answer("break", "move_major.sh")
        run = self.deploy(move=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertTrue(self.runs())
        self.assertEqual(
            [SERVICE, SERVICE],
            [c[-1] for c in run["calls"] if c[1:3] == ["service", "update"]],
        )
        self.assertEqual(["18/docker"], self.content(self.data))


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestMoveOnNfs(TestMoveInASwarm):
    nfs = True

    def test_the_way_back_removes_the_helpers_of_every_node(self) -> None:
        write_cluster(self.data, "18", "19/docker.moving/old")
        run = self.deploy(move=False)
        self.assert_starts(run, "18")
        removed = {c[0] for c in run["calls"] if c[1:3] == ["rm", "--force"]}
        self.assertEqual({"node-a", "node-b"}, removed)

    def test_a_server_on_a_node_outside_the_group_stays(self) -> None:
        self.swarm("id-x", "postgres:18", {"node-x": "id-x"})
        run = self.deploy(move=True)
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("runs on node-x", run["output"])
        self.assertTrue(self.runs())
        self.assertEqual(["18/docker"], self.content(self.data))

    def test_local_data_moves_once_on_its_node_and_stays_there(self) -> None:
        run = self.deploy(move=True)
        self.assert_starts(run, "19")
        self.assertEqual(1, _verbs(run).count("run --detach"))
        self.assertEqual(["18/docker", "19/docker"], self.content(self.data))

        again = self.deploy(move=True)
        self.assert_starts(again, "19")
        self.assertLessEqual(set(_verbs(again)), READING_SWARM)


if __name__ == "__main__":
    unittest.main()
