# covers: roles/svc-db-redis/files/shell/kubernetes/keeper.sh roles/svc-db-redis/files/shell/kubernetes/common.sh
"""What the keeper does with what the instances and the Sentinels say."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from tests.utils.wait import within

from ._cluster import ADDRESSES, SCRIPTS

if TYPE_CHECKING:
    from collections.abc import Callable

OWN, SECOND, THIRD = ADDRESSES
STAND_IN = Path(__file__).parent / "fixtures/keeper/cli.sh"
LOOKS = 9
WITHOUT_DATA = {"master_host": "127.0.0.1", "master_port": "2"}
UNDECIDED = {"master_host": "127.0.0.1", "master_port": "1"}
FOLLOWS = {
    "master_host": SECOND,
    "master_port": "6379",
    "master_link_status": "up",
    "master_last_io_seconds_ago": "1",
    "aof_rewrite_in_progress": "0",
    "aof_rewrite_scheduled": "0",
}
CUT = {
    **FOLLOWS,
    "master_link_status": "down",
    "master_last_io_seconds_ago": "-1",
    "master_link_down_since_seconds": "9",
}
WRITER = {"role": "master"}
OPENS = "REPLICAOF NO ONE"
CLOSES = "REPLICAOF 127.0.0.1 1"
PREFERRED = "CONFIG SET replica-priority 100"
AVOIDED = "CONFIG SET replica-priority 0"


def _holds(age: int) -> dict[str, str]:
    place = f"127.{age // 65536}.{age // 256 % 256}.{age % 256}"
    return {"master_host": place, "master_port": "3", "slave_priority": "0"}


class TestKeeperDecides(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.asked = self.folder / "asked"
        programs = self.folder / "bin"
        programs.mkdir()
        shutil.copy2(STAND_IN, programs / "redis-cli")
        (self.folder / "password").write_text("a")
        self.env = {
            "PATH": f"{programs}:{os.environ['PATH']}",
            "ANSWERS": str(self.folder),
            "SCRIPTS": str(SCRIPTS),
            "INSTANCES": " ".join(ADDRESSES),
            "OWN_ADDRESS": OWN,
            "REDIS_PORT": "6379",
            "SENTINEL_PORT": "26379",
            "MASTER_NAME": "redis",
            "SENTINEL_USER": "sentinel",
            "PASSWORD_FILE": str(self.folder / "password"),
            "ANSWER_SECONDS": "5",
            "INTERVAL_SECONDS": "0",
            "PATIENCE": "2",
            "SILENCE_SECONDS": "25",
            "QUORUM": "2",
            "COMPLETE_FILE": str(self.folder / "complete"),
            "HEARD_FILE": str(self.folder / "heard"),
        }

    def _says(self, address: str, state: dict[str, str], priority: str = "50") -> None:
        fields = {
            "role": "slave",
            "master_sync_in_progress": "0",
            "loading": "0",
            "slave_priority": priority,
            **state,
        }
        text = "".join(f"{key}:{value}\r\n" for key, value in fields.items())
        (self.folder / f"{address}.info").write_text(text)

    def _heard(self, ago: int) -> None:
        (self.folder / "heard").write_text(f"{int(time.time()) - ago}\n")

    def _named(self, writer: str, *sentinels: str, watched: str = "") -> None:
        for address in sentinels:
            (self.folder / f"{address}.sentinel").write_text(
                f"name\nredis\nip\n{watched or writer}\nconfig-epoch\n5\n"
                f"{writer}\n6379\n"
            )

    def _done(
        self,
        *marks: str,
        ordinal: int = 0,
        then: Callable[[], None] | None = None,
    ) -> set[str]:
        """
        Args:
            marks: the marks the volume holds at the start.
            ordinal: the number of the instance.
            then: a change after the first looks, followed by as many again.

        Returns:
            What the keeper changed at its instance during several looks, and
            at others with their address.
        """
        self.asked.write_text("")
        for mark in marks:
            (self.folder / mark).touch()
        addresses = [address for address in ADDRESSES if address != OWN]
        addresses.insert(ordinal, OWN)
        env = {**self.env, "INSTANCES": " ".join(addresses), "ORDINAL": str(ordinal)}
        keeper = subprocess.Popen(
            ["/bin/sh", str(SCRIPTS / "keeper.sh")],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

        def looks() -> int:
            return self._questions().count(f"{OWN} INFO replication persistence")

        try:
            seen = within(30, lambda: looks() > LOOKS)
            if then:
                then()
                more = looks() + LOOKS
                seen = within(30, lambda: looks() > more)
        finally:
            keeper.terminate()
            _out, error = keeper.communicate()
        self.assertTrue(seen, error.decode())
        return {
            line.removeprefix(f"{OWN} ")
            for line in self._questions()
            if any(
                word in line
                for word in ("REPLICAOF", "CONFIG SET", "FAILOVER", "SHUTDOWN")
            )
        }

    def _questions(self) -> list[str]:
        return self.asked.read_text().splitlines()  # nocheck: cache-read  grows

    def _is_complete(self) -> bool:
        return (self.folder / "complete").exists()

    def _picked(self, done: set[str]) -> bool:
        return any(line.startswith("CONFIG SET") for line in done - {AVOIDED})

    def test_the_first_instance_founds_only_while_all_say_that_they_are_empty(
        self,
    ) -> None:
        self._says(OWN, WITHOUT_DATA)
        self._says(SECOND, WITHOUT_DATA)
        with self.subTest("one is silent"):
            self.assertNotIn(OPENS, self._done())
            self.assertFalse(self._is_complete())
        with self.subTest("one may hold data"):
            self._says(THIRD, UNDECIDED)
            self.assertNotIn(OPENS, self._done())
        with self.subTest("all are empty"):
            self._says(THIRD, WITHOUT_DATA)
            self.assertIn(OPENS, self._done())
            self.assertTrue(self._is_complete())

    def test_no_other_instance_founds(self) -> None:
        for address in ADDRESSES:
            self._says(address, WITHOUT_DATA)
        self.assertNotIn(OPENS, self._done(ordinal=1))

    def test_an_instance_with_data_waits_for_two_sentinels(self) -> None:
        self._says(OWN, UNDECIDED)
        self._named(OWN, OWN)
        self.assertNotIn(OPENS, self._done("complete"))
        self._named(OWN, SECOND)
        self.assertIn(OPENS, self._done("complete"))

    def test_an_instance_without_data_gives_the_writes_away(self) -> None:
        self._says(OWN, WITHOUT_DATA)
        self._named(OWN, *ADDRESSES)
        done = self._done()
        self.assertNotIn(OPENS, done)
        self.assertIn("SENTINEL FAILOVER redis", done)

    def test_a_writer_without_data_closes(self) -> None:
        self._says(OWN, WRITER)
        self.assertIn("REPLICAOF 127.0.0.1 2", self._done())

    def test_a_writer_is_no_replica_to_pick(self) -> None:
        self._says(OWN, WRITER)
        self.assertEqual({AVOIDED}, self._done("complete"))

    def test_a_writer_that_was_replaced_closes_at_once(self) -> None:
        self._says(OWN, WRITER)
        self.env["PATIENCE"] = "99"
        self._named(OWN, *ADDRESSES)
        done = self._done("complete", then=lambda: self._named(SECOND, SECOND, THIRD))
        self.assertIn(CLOSES, done)

    def test_a_writer_that_no_sentinel_has_named_yet_has_some_time(self) -> None:
        self._says(OWN, WRITER)
        self._named(SECOND, *ADDRESSES)
        self.assertIn(CLOSES, self._done("complete"))
        self.env["PATIENCE"] = "99"
        self.assertNotIn(CLOSES, self._done("complete"))

    def test_one_sentinel_is_not_enough_to_close_a_writer(self) -> None:
        self._says(OWN, WRITER)
        self._named(SECOND, OWN)
        self.assertNotIn(CLOSES, self._done("complete"))

    def test_a_replica_that_has_copied_can_be_picked_and_notes_the_time(self) -> None:
        self._says(OWN, FOLLOWS)
        before = int(time.time())
        self.assertIn(PREFERRED, self._done())
        self.assertTrue(self._is_complete())
        mark = self.folder / "heard"
        heard = int(mark.read_text())  # nocheck: cache-read  it changes
        self.assertGreaterEqual(heard, before - 1)
        self.assertLess(heard, int(time.time()))

    def test_a_replica_that_hears_nothing_from_its_writer_says_so(self) -> None:
        self._says(OWN, {**FOLLOWS, "master_last_io_seconds_ago": "40"})
        done = self._done("complete")
        self.assertFalse(self._picked(done), done)
        self.assertIn("REPLICAOF 127.0.0.1 1", done)
        mark = self.folder / "heard"
        heard = int(mark.read_text())  # nocheck: cache-read  it changes
        self.assertLess(heard, int(time.time()) - 39)

    def test_an_instance_that_has_not_copied_since_it_started_says_so(self) -> None:
        self._says(OWN, CUT)
        done = self._done("complete")
        self.assertFalse(self._picked(done), done)
        self.assertIn("REPLICAOF 127.0.0.1 1", done)

    def test_it_waits_for_its_copy_while_the_writer_answers(self) -> None:
        self._says(OWN, CUT)
        self._says(SECOND, WRITER)
        for marks in (("complete",), ()):
            with self.subTest(marks=marks):
                (self.folder / "complete").unlink(missing_ok=True)
                self.assertEqual({AVOIDED}, self._done(*marks))

    def test_only_the_instance_with_the_newest_data_can_be_picked(self) -> None:
        self._says(OWN, UNDECIDED)
        self._named(THIRD, OWN, SECOND)
        self.env["PATIENCE"] = "20"
        cases = (
            ("the other one holds older data", _holds(2_000_000), True),
            ("the other one is as old", _holds(590), True),
            ("the other one holds newer data", _holds(300), False),
            ("the other one holds no data", WITHOUT_DATA, True),
            ("the other one has not said how old it is", UNDECIDED, False),
            ("the other one is still loading", {**_holds(900), "loading": "1"}, False),
            ("the other one was cut off just now", CUT, False),
        )
        for name, other, picked in cases:
            with self.subTest(name):
                self._says(SECOND, other)
                self._heard(600)
                done = self._done("complete")
                self.assertEqual(picked, self._picked(done), done)
                self.assertTrue(
                    any(line.startswith("REPLICAOF 127.0.2.") for line in done), done
                )

    def test_a_sentinel_that_waits_for_a_dead_writer_starts_again(self) -> None:
        self._says(OWN, UNDECIDED)
        self._named(SECOND, *ADDRESSES, watched=THIRD)
        with self.subTest("for a short time"):
            self.assertNotIn("SHUTDOWN", self._done("complete"))
        self.env["SILENCE_SECONDS"] = "0"
        with self.subTest("for too long"):
            self.assertIn("SHUTDOWN", self._done("complete"))
        with self.subTest("the writer answers"):
            self._says(SECOND, WRITER)
            self.assertNotIn("SHUTDOWN", self._done("complete"))
        with self.subTest("it waits for none"):
            (self.folder / f"{SECOND}.info").unlink()
            self._named(SECOND, *ADDRESSES)
            self.assertNotIn("SHUTDOWN", self._done("complete"))

    def test_only_the_named_writer_may_be_silent(self) -> None:
        self._says(OWN, UNDECIDED)
        self._says(THIRD, _holds(900))
        self._heard(600)
        self._named(THIRD, OWN, THIRD)
        self.assertFalse(self._picked(self._done("complete")))
        self._named(SECOND, OWN, THIRD)
        self.assertTrue(self._picked(self._done("complete")))

    def test_it_forgets_in_one_step_how_long_its_link_was_away(self) -> None:
        self._says(OWN, {**UNDECIDED, "master_link_down_since_seconds": "90"})
        self._heard(600)
        self._done("complete")
        asked = self.asked.read_text()  # nocheck: cache-read  grows
        self.assertRegex(
            asked,
            rf"(?m)^{OWN} MULTI\nREPLICAOF NO ONE\nREPLICAOF 127\.0\.2\.\d+ 3\nEXEC$",
        )


if __name__ == "__main__":
    unittest.main()
