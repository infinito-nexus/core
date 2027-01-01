# covers: roles/svc-bkp-kubernetes-2-local/files/** utils/kubernetes/** utils/recovery/** roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/_*.py roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/**

from __future__ import annotations

import json
import shutil
import unittest

from utils.kubernetes.backup.replay import names
from utils.kubernetes.backup.workloads import RESTORE_MARK

from ._case import QUIET
from ._engine import BOARD, NOTES, EngineCase, MariaDBCase


class TestCentralRestore(EngineCase, unittest.TestCase):
    def test_an_app_comes_back_with_its_database_alone(self) -> None:
        generation = self.generation()
        before = self.engine()
        self.write("second")
        code, said = self.recover(generation, BOARD)
        self.assertEqual(code, 0, said)
        self.assertEqual(
            self.words(), {"files": "first", "board": "first", "notes": "second"}
        )
        after = self.engine()
        self.assertEqual(after.keys(), before.keys())
        self.assertEqual(after["board"], before["board"])
        self.assertEqual(after["notes"], {**before["notes"], "text": "second"})
        self.assertFalse([call for call in self.calls() if f"scale {NOTES}" in call])
        self.assert_everything_runs()

    def test_every_app_comes_back(self) -> None:
        generation = self.generation()
        self.write("second")
        code, said = self.recover(generation)
        self.assertEqual(code, 0, said)
        self.assertEqual({*self.words().values()}, {"first"})
        self.assert_everything_runs()

    def test_a_database_that_is_refused_stays_and_holds_its_app(self) -> None:
        generation = self.generation()
        self.write("second")
        before = self.engine()
        self.change(BOARD, taken={"board": self.ADMINISTRATOR})
        code, said = self.recover(generation)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {BOARD}: .* an administrator owns")
        self.assertEqual(self.engine().keys(), before.keys())
        self.assertEqual(self.words()["board"], "second")
        self.assertEqual(self.words()["notes"], "first")
        (board,) = self.read_cluster()[BOARD]["deployments"]
        self.assertEqual(board["spec"]["replicas"], 0)
        self.assertIn(RESTORE_MARK, board["metadata"]["annotations"])

    def test_a_database_an_administrator_owns_stops_no_app(self) -> None:
        generation = self.generation()
        self.write("second")
        seen = len(self.calls())
        (self.root / "engine" / "board" / "owner").write_text(self.ADMINISTRATOR)
        code, said = self.recover(generation, BOARD)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {BOARD}: an administrator owns")
        self.assertEqual({*self.words().values()}, {"second"})
        self.assertEqual([], self.calls()[seen:])
        self.assert_everything_runs()

    def test_a_restore_without_its_caller_changes_nothing_later(self) -> None:
        generation = self.generation()
        self.write("second")
        seen, before = len(self.calls()), self.engine()
        self.change(self.ENGINE, dies_in=f"replay/central/{self.KEY}.sh")
        code, said = self.recover(generation, BOARD)
        self.assertEqual(code, 1, said)
        self.await_call("ended alone", seen)
        after = self.engine()
        self.assertEqual(before, {name: after[name] for name in before})
        self.change(self.ENGINE, dies_in="")
        code, said = self.recover(generation, BOARD)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.words()["board"], "first")
        self.assertEqual({"board", "notes", self.OPERATED}, {*self.engine()})

    def test_a_restore_whose_answer_gets_lost_tells_the_truth(self) -> None:
        generation = self.generation()
        self.write("second")
        self.change(self.ENGINE, unanswered=f"replay/central/{self.KEY}.sh")
        code, said = self.recover(generation, BOARD)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.words()["board"], "first")
        self.change(BOARD, taken={"board": self.ADMINISTRATOR})
        code, said = self.recover(generation, BOARD)
        self.assertEqual(code, 1)
        self.assertRegex(said, f"FAILED {BOARD}: .* an administrator owns")

    def test_a_restore_leaves_the_running_one_of_another_app_alone(self) -> None:
        generation = self.generation()
        (fresh, replaced), again = (names("board") for _run in range(2))
        self.assertTrue({fresh, replaced}.isdisjoint(again))
        for name in (fresh, replaced):
            self.give_database(name, "board")
        code, said = self.recover(generation, NOTES)
        self.assertEqual(code, 0, said)
        self.assertLessEqual({fresh, replaced}, self.engine().keys())
        code, said = self.recover(generation, BOARD)
        self.assertEqual(code, 0, said)
        self.assertEqual({"board", "notes", self.OPERATED}, {*self.engine()})

    def test_an_app_keeps_its_files_beside_a_database_no_backup_holds(self) -> None:
        folder = self.root / "engine" / "board"
        folder.rename(self.root / "later")
        self.assertEqual(self.back_up()[0], 1)
        generation = self.saved()[-1]
        (self.root / "later").rename(folder)
        self.write("second")
        code, said = self.recover(generation, BOARD)
        self.assertEqual(code, 1)
        self.assertIn(f"does not hold {BOARD}/{self.KEY}_board", said)
        self.assertEqual({*self.words().values()}, {"second"})
        self.assert_everything_runs()
        code, said = self.recover(generation, BOARD, "--incomplete")
        self.assertEqual(code, 0, said)
        self.assertEqual(
            self.words(), {"files": "first", "board": "second", "notes": "second"}
        )

    def test_a_database_the_engine_does_not_hold_changes_nothing(self) -> None:
        generation = self.generation()
        self.write("second")
        shutil.rmtree(self.root / "engine" / "board")
        code, said = self.recover(generation, BOARD)
        self.assertEqual(code, 1)
        self.assertIn(f"{BOARD} has no volume {self.KEY}_board; deploy it", said)
        marker = self.volume(BOARD, "uploads") / "marker"
        self.assertEqual(self.word(marker), "second")
        self.assert_everything_runs()

    def test_files_of_an_instance_never_replace_it(self) -> None:
        instance = self.volume(self.ENGINE, "instance-1") / "PG_VERSION"
        instance.write_text("first")
        cluster = self.read_cluster()
        self.change(self.ENGINE, claims=["instance-1"])
        del cluster[self.ENGINE]["instances"]
        self.write_cluster(cluster)
        self.apps = {self.ENGINE: QUIET}
        generation = self.generation()
        self.assertTrue((generation / self.ENGINE / "instance-1").is_dir())
        self.change(self.ENGINE, instances={"instance-1": "primary"})
        instance.write_text("second")
        for more in ((), ("--incomplete",)):
            with self.subTest(more=more):
                code, said = self.recover(generation, self.ENGINE, *more)
                self.assertEqual(code, 1)
                self.assertIn("files never replace them", said)
                self.assertEqual(self.word(instance), "second")

    def test_a_database_no_app_has_comes_back_with_the_engine(self) -> None:
        self.give_database("left-behind", "somebody").joinpath("text").write_text("one")
        generation = self.generation()
        self.text("left-behind").write_text("two")
        self.write("second")
        code, said = self.recover(generation, self.ENGINE)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.word(self.text("left-behind")), "one")
        self.assertEqual({*self.words().values()}, {"second"})

    def test_a_dropped_database_no_app_has_holds_no_other(self) -> None:
        for name in ("left-behind", "dropped"):
            self.give_database(name, "somebody").joinpath("text").write_text("one")
        generation = self.generation()
        shutil.rmtree(self.root / "engine" / "dropped")
        self.text("left-behind").write_text("two")
        code, said = self.recover(generation, self.ENGINE)
        self.assertEqual(code, 1, said)
        self.assertIn("bring back the rest with --incomplete", said)
        self.assertEqual(self.word(self.text("left-behind")), "two")
        code, said = self.recover(generation, self.ENGINE, "--incomplete")
        self.assertEqual(code, 0, said)
        self.assertIn(f"stays in the backup: {self.ENGINE}/{self.KEY}_dropped", said)
        self.assertEqual(self.word(self.text("left-behind")), "one")

    def test_a_database_an_app_took_over_comes_back_with_the_app_only(self) -> None:
        apps = self.apps
        self.apps = {**apps, NOTES: QUIET}
        generation = self.generation()
        self.apps = apps
        self.write("second")
        code, said = self.recover(generation, self.ENGINE)
        self.assertEqual(code, 1, said)
        self.assertEqual(self.words()["notes"], "second")
        code, said = self.recover(generation, NOTES)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.words()["notes"], "first")
        self.assertEqual(self.words()["board"], "second")
        self.assert_everything_runs()

    def test_a_manifest_with_an_odd_name_changes_nothing(self) -> None:
        self.give_database("left-behind", "somebody")
        generation = self.generation()
        self.write("second")
        path = generation / "manifest.json"
        text = path.read_text()  # nocheck: cache-read  own file
        odd = text.replace(f"{self.KEY}_left-behind", f"{self.KEY}_../../notes")
        path.write_text(odd)
        code, said = self.recover(generation)
        self.assertEqual(code, 1)
        self.assertIn("is no name a backup can use", said)
        self.assertEqual({*self.words().values()}, {"second"})

    def test_a_backup_that_lost_a_database_replaces_nothing(self) -> None:
        self.change(self.ENGINE, instances={"instance-1": "replica"})
        self.assertEqual(self.back_up()[0], 1)
        self.change(self.ENGINE, instances={"instance-1": "primary"})
        self.write("second")
        code, said = self.recover(self.saved()[-1], BOARD)
        self.assertEqual(code, 1)
        self.assertIn(f"does not hold {BOARD}/{self.KEY}_board", said)
        self.assertEqual({*self.words().values()}, {"second"})

    def test_a_dump_that_arrives_cut_replaces_nothing(self) -> None:
        generation = self.generation()
        path = generation / "manifest.json"
        document = json.loads(path.read_text())  # nocheck: cache-read  own file
        document["volumes"][f"{BOARD}/{self.KEY}_board"]["bytes"] += 1
        path.write_text(json.dumps(document))
        self.write("second")
        code, _said = self.recover(generation, BOARD)
        self.assertEqual(code, 1)
        self.assertEqual({*self.words().values()}, {"second"})


class TestCentralRestoreOfMariaDB(MariaDBCase, TestCentralRestore):
    def test_the_views_and_triggers_of_the_backup_replace_newer_ones(self) -> None:
        generation = self.generation()
        code = self.root / "engine" / "board" / "code"
        before = self.word(code)
        code.write_text("code view of a later release\n")
        done, said = self.recover(generation, BOARD)
        self.assertEqual(done, 0, said)
        self.assertEqual(before, self.word(code))

    def test_the_other_apps_do_not_wait_for_a_whole_table(self) -> None:
        generation = self.generation()
        self.write("second")
        code, said = self.recover(generation, BOARD)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.words()["board"], "first")
        self.assertFalse((self.root / "one_transaction").exists())

    def test_an_instance_that_is_not_the_writer_takes_nothing(self) -> None:
        generation = self.generation()
        self.write("second")
        for calls in (0, 1):
            with self.subTest(calls=calls):
                (self.root / "writes_for").write_text(str(calls))
                code, said = self.recover(generation, BOARD)
                self.assertEqual(code, 1)
                self.assertIn("this instance is not the writer", said)
                self.assertEqual(self.words()["board"], "second")

    def test_sql_of_a_manifest_with_an_unknown_engine_runs_nowhere(self) -> None:
        self.give_database("left-behind", "somebody")
        generation = self.generation()
        self.write("second")
        path = generation / "manifest.json"
        document = json.loads(path.read_text())  # nocheck: cache-read  own file
        entry = document["volumes"][f"{self.ENGINE}/{self.KEY}_left-behind"]
        entry["engine"] = "../shell"
        path.write_text(json.dumps(document))
        code, said = self.recover(generation, self.ENGINE)
        self.assertEqual(code, 1)
        self.assertIn("is no engine a backup knows", said)
        self.assertEqual({*self.words().values()}, {"second"})


if __name__ == "__main__":
    unittest.main()
