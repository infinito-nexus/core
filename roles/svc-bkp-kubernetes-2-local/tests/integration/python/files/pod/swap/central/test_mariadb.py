# covers: roles/svc-bkp-kubernetes-2-local/files/shell/pod/swap/central/mariadb.sh roles/svc-bkp-kubernetes-2-local/files/sql/mariadb/** tests/utils/mariadb/backup.py roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/fixtures/engine/** utils/kubernetes/backup/**
from __future__ import annotations

import unittest

from tests.utils.mariadb.backup import NEW, OLD, OWNER, MariaDBProgramCase


class TestSwap(MariaDBProgramCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.program, *self.given = self.calls(NEW).swap
        self.fresh = self.given[1]
        self.give(self.fresh, OWNER, NEW)

    def code(self) -> set[str]:
        """
        Returns:
            The triggers and views of the database ``board``.
        """
        held = self.server / "board" / "code"
        return {*held.read_text().splitlines()}  # nocheck: cache-read  own file

    def exchange(self) -> None:
        done = self.start(self.program, *self.given, text="")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual({"board": NEW, "notes": OLD}, self.rows())

    def refuse(self, fails: str, says: str) -> None:
        """
        Args:
            fails: how the exchange breaks off, as ``fixtures/engine/mariadb`` names it.
            says: what the program tells about the triggers and views then.
        """
        (self.root / "fails").write_text(fails)
        done = self.start(self.program, *self.given, text="")
        self.assertNotEqual(0, done.returncode)
        self.assertIn(says, done.stderr)

    def refuse_after_the_move(self, fails: str) -> None:
        """
        Args:
            fails: as in :meth:`refuse`.
        """
        self.refuse(fails, "without their triggers")
        self.assertEqual(NEW, self.rows()["board"])
        self.assertFalse((self.server / "board" / "code").exists())

    def test_the_new_database_takes_the_place_and_nothing_is_left(self) -> None:
        self.exchange()
        self.assertEqual(
            {"board", "notes"}, {path.name for path in self.server.iterdir()}
        )
        self.assertEqual(
            {f"code trigger of {self.fresh}", f"code view of {self.fresh}"}, self.code()
        )

    def test_an_instance_that_is_not_the_writer_changes_nothing(self) -> None:
        (self.root / "writes_for").write_text("0")
        before = self.rows()
        done = self.start(self.program, *self.given, text="")
        self.assertNotEqual(0, done.returncode)
        self.assertEqual(before, self.rows())

    def test_tables_that_do_not_move_keep_their_triggers_and_views(self) -> None:
        before, code = self.rows(), self.code()
        self.refuse("before", "are back")
        self.assertEqual(before, self.rows())
        self.assertEqual(code, self.code())

    def test_new_tables_never_get_the_triggers_of_the_old_ones(self) -> None:
        self.refuse_after_the_move("after")

    def test_it_says_when_the_triggers_and_views_cannot_come_back(self) -> None:
        (self.server / "board" / "refuses").touch()
        self.refuse("before", "are missing")

    def break_one(self, kind: str) -> set[str]:
        """
        Args:
            kind: ``trigger`` or ``view``, of which the live database gets one that
                nobody can read.

        Returns:
            The triggers and views that can be read.
        """
        whole = self.code()
        with (self.server / "board" / "code").open("a") as held:
            held.write(f"code {kind} broken\n")
        (self.server / "board" / "broken").write_text(kind)
        return whole

    def test_a_database_with_a_broken_view_can_be_replaced(self) -> None:
        self.break_one("view")
        self.exchange()
        self.assertIn(f"code view of {self.fresh}", self.code())

    def test_what_can_be_read_beside_a_broken_view_comes_back(self) -> None:
        whole = self.break_one("view")
        self.refuse("before", "cannot be read")
        self.assertEqual(whole, self.code())

    def test_what_can_be_read_beside_a_broken_trigger_comes_back(self) -> None:
        whole = self.break_one("trigger")
        self.refuse("before", "cannot be read")
        self.assertEqual(whole, self.code())

    def test_tables_that_a_session_holds_end_the_exchange_in_time(self) -> None:
        (self.server / "board" / "held").touch()
        self.refuse("before", "are missing")

    def test_an_exchange_that_outlives_its_client_gets_no_old_trigger(self) -> None:
        self.refuse_after_the_move("client")

    def test_it_claims_nothing_when_the_server_is_gone(self) -> None:
        self.refuse("gone", "nobody can say")

    def test_an_exchange_that_has_begun_ends_without_its_caller(self) -> None:
        (self.root / "fails").write_text("caller")
        self.exchange()


if __name__ == "__main__":
    unittest.main()
