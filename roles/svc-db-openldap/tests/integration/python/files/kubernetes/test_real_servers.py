# covers: roles/svc-db-openldap/files/shell/kubernetes/**
# covers: roles/svc-db-openldap/files/ldif/kubernetes/**
# covers: roles/svc-db-openldap/meta/services.yml
# covers: utils/roles/openldap_ha.py
# covers: utils/roles/db/openldap_cluster.py
# covers: roles/svc-bkp-kubernetes-2-local/files/shell/pod/dump/central/openldap.sh
"""Three real OpenLDAP servers, driven by the programs of the pods."""

from __future__ import annotations

import signal
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.utils.wait import within
from utils.kubernetes.backup.content import CLOSING

from ._cluster import (
    SEND_SECONDS,
    Cluster,
    Instance,
    SlowPath,
    is_missing_a_program,
    tree,
)

FIRST, SECOND = "a" * 16, "b" * 16
USERS = 400
SLOW_USERS = 3000
OPENED = 25
ELECTOR_WAITS = 5


@unittest.skipIf(is_missing_a_program(), "needs slapd and namespaces of its own")
class TestRealServers(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cluster = Cluster(Path(folder.name))
        self.addCleanup(self.cluster.kill)

    def _load(
        self, instance: Instance, name: str, users: int, current: str = ""
    ) -> None:
        done = instance.load(name, tree(users), current=current)
        self.assertEqual(0, done.returncode, done.stderr.decode())
        self.assertEqual(str(users + 3), done.stdout.decode().strip())

    def _open(self, *instances: Instance) -> None:
        for instance in instances:
            self.assertTrue(within(OPENED, instance.is_open), self.cluster.logs())

    def _whole(self, users: int = USERS) -> list[Instance]:
        """
        Returns:
            Three instances that hold one directory. The last one had it first,
            and it is the writer.
        """
        first, second, last = self.cluster.instances
        self._load(last, FIRST, users)
        last.start(FIRST, is_writer=True)
        self._open(last)
        first.start(FIRST)
        second.start(FIRST)
        self._open(first, second)
        return [first, second, last]

    def test_every_instance_holds_the_same_entries_and_groups(self) -> None:
        first, second, last = self._whole()
        held = last.entries()
        self.assertEqual(USERS + 3, len(held))
        self.assertEqual(USERS, sum("memberOf: cn=all," in entry for entry in held))
        self.assertEqual(held, first.entries())
        self.assertEqual(held, second.entries())

    def test_an_instance_without_the_directory_makes_none(self) -> None:
        for instance in self.cluster.instances:
            instance.start(FIRST)
        opened = within(8, lambda: any(i.is_open() for i in self.cluster.instances))
        self.assertFalse(opened, self.cluster.logs())
        self.assertEqual([[]] * 3, [i.complete() for i in self.cluster.instances])

    def test_no_instance_answers_before_it_holds_the_whole_directory(self) -> None:
        first, _, last = self.cluster.instances
        self._load(last, FIRST, SLOW_USERS)
        last.start(FIRST, is_writer=True)
        self._open(last)
        first.start(FIRST)
        self._open(first)
        self.assertEqual(SLOW_USERS + 3, len(first.entries()))
        self.assertEqual([FIRST], first.complete())

    def test_a_copy_that_broke_off_starts_again(self) -> None:
        first, _, last = self.cluster.instances
        self._load(last, FIRST, SLOW_USERS)
        last.start(FIRST, is_writer=True)
        self._open(last)
        first.start(FIRST)
        files = first.data / FIRST / "data.mdb"
        self.assertTrue(
            within(10, lambda: files.exists() and files.stat().st_size > 200_000)
        )
        first.end()
        self.assertEqual([], first.complete())
        first.start(FIRST)
        self._open(first)
        self.assertEqual(last.entries(), first.entries())

    def test_an_instance_that_lost_its_disk_copies_it_again(self) -> None:
        first, second, last = self._whole()
        first.end()
        first.lose_disk()
        self.assertTrue(last.add("while-it-was-away"))
        first.start(FIRST)
        self._open(first)
        self.assertEqual(last.entries(), first.entries())
        self.assertTrue(within(10, lambda: second.entries() == last.entries()))

    def test_two_instances_that_copy_do_not_open_for_each_other(self) -> None:
        first, second, last = self._whole()
        for instance in (first, second, last):
            instance.end()
        first.lose_disk()
        second.lose_disk()
        first.start(FIRST)
        second.start(FIRST)
        opened = within(8, lambda: first.is_open() or second.is_open())
        self.assertFalse(opened, self.cluster.logs())
        last.start(FIRST)
        self._open(first, second)
        self.assertEqual(last.entries(), first.entries())

    def test_all_instances_start_again_at_once_with_what_they_had(self) -> None:
        instances = self._whole()
        held = instances[2].entries()
        for instance in instances:
            instance.end()
        for instance in instances:
            instance.start(FIRST)
        self._open(*instances)
        self.assertEqual([held] * 3, [instance.entries() for instance in instances])

    def test_a_writer_that_died_shares_the_write_nobody_else_had(self) -> None:
        first, second, last = self._whole(5)
        self.assertTrue(last.add("everywhere"))
        self.assertTrue(within(5, lambda: len(second.entries()) == 9))
        last.ask_to_leave()
        self.assertTrue(within(10, last.has_ended), self.cluster.logs())
        for other in (first, second):
            other.end()
        last.start(FIRST, is_writer=True)
        self._open(last)
        self.assertTrue(within(5, lambda: last.add("only-here")))
        last.end()
        first.start(FIRST, is_writer=True)
        second.start(FIRST)
        self._open(first, second)
        self.assertTrue(within(5, lambda: first.add("after")))
        with ThreadPoolExecutor(1) as beside:
            writes = beside.submit(lambda: [first.add(f"n{n}") for n in range(300)])
            last.start(FIRST)
            self._open(last)
        self.assertEqual([True] * 300, writes.result())

        def is_everywhere() -> bool:
            return all(len(i.entries()) == 311 for i in self.cluster.instances)

        self.assertTrue(within(20, is_everywhere), self.cluster.logs())
        held = last.entries()
        self.assertEqual([held] * 2, [first.entries(), second.entries()])

    def test_an_instance_of_an_older_directory_changes_no_newer_one(self) -> None:
        first, second, last = self._whole()
        self._load(last, SECOND, 5, current=FIRST)
        last.end()
        last.start(SECOND, is_writer=True)
        self._open(last)
        first.end()
        first.start(SECOND)
        self._open(first)
        self.assertEqual(
            [[SECOND], [FIRST], [SECOND]],
            [i.complete() for i in self.cluster.instances],
        )
        self.assertTrue(last.add("newer"))
        self.assertTrue(within(10, lambda: len(first.entries()) == 9))
        self.assertEqual(9, len(last.entries()))
        self.assertEqual(USERS + 3, len(second.entries()))

    def test_entries_that_do_not_arrive_complete_leave_everything_as_it_is(
        self,
    ) -> None:
        *_, last = self._whole()
        held = last.entries()
        done = last.load(SECOND, tree(5), checksum="0" * 64, current=FIRST)
        self.assertNotEqual(0, done.returncode)
        done = last.load(SECOND, tree(5) + b"\ndn: nonsense\n", current=FIRST)
        self.assertNotEqual(0, done.returncode)
        self.assertEqual([FIRST], last.complete())
        self.assertFalse((last.data / SECOND).exists())
        self.assertEqual(held, last.entries())

    def test_a_backup_brings_every_entry_back_with_password_and_groups(self) -> None:
        first, _, last = self._whole()
        held, saved = last.entries(), last.dump()
        self.assertIn("userPassword", held[0])
        self.assertTrue(saved.endswith(CLOSING["openldap"]))
        self.assertTrue(last.add("later"))
        done = last.load(SECOND, saved, current=FIRST)
        self.assertEqual(0, done.returncode, done.stderr.decode())
        self.assertEqual(USERS + 4, len(last.entries()))
        for instance in (last, first):
            instance.end()
            instance.start(SECOND)
            self._open(instance)
            self.assertEqual(held, instance.entries())

    def test_no_name_leaves_the_volume(self) -> None:
        last = self.cluster.instances[2]
        for name in ("../../elsewhere", "", "A" * 16):
            with self.subTest(name=name):
                self.assertNotEqual(0, last.load(name, tree(1)).returncode)
        self.assertEqual([], [i for i in last.data.iterdir() if i.is_dir()])

    def test_a_writer_that_leaves_waits_no_longer_for_others_that_are_silent(
        self,
    ) -> None:
        first, second, last = self._whole()
        for other in (first, second):
            other.signal(signal.SIGSTOP)
        self.assertTrue(last.add("the-last-one"))
        last.ask_to_leave()
        longest = int(last.env["LEAVE_SECONDS"]) + 3 * int(last.env["ANSWER_SECONDS"])
        self.assertTrue(within(longest, last.has_ended), self.cluster.logs())

    def test_a_writer_closes_while_another_instance_takes_nothing(self) -> None:
        first, _, last = self._whole(5)
        first.signal(signal.SIGSTOP)
        self.assertTrue(last.add_large(200, 100_000), self.cluster.logs())
        self.assertTrue(last.close_writes(ELECTOR_WAITS), self.cluster.logs())
        self.assertFalse(last.add("too-late"))

    def test_who_takes_little_all_the_time_gets_the_whole_answer(self) -> None:
        last = self.cluster.instances[2]
        self._load(last, FIRST, 5)
        last.start(FIRST, is_writer=True)
        self._open(last)
        self.assertTrue(last.add_large(200, 100_000), self.cluster.logs())
        path = SlowPath(last, 4 * SEND_SECONDS)
        self.assertEqual(200, last.large(path.url), self.cluster.logs())

    def test_an_instance_ends_although_its_server_hangs(self) -> None:
        for name, told in (("leaves", True), ("without its elector", False)):
            with self.subTest(name):
                self.cluster.kill()
                last = self.cluster.instances[2]
                last.lose_disk()
                self._load(last, FIRST, 5)
                last.start(FIRST, is_writer=True)
                self._open(last)
                last.hang()
                if told:
                    last.ask_to_leave()
                else:
                    last.lose_elector()
                longest = 3 * int(last.env["LEAVE_SECONDS"]) + 4
                self.assertTrue(within(longest, last.has_ended), self.cluster.logs())
                last.start(FIRST)
                self._open(last)
                self.assertEqual(8, len(last.entries()))

    def test_a_writer_that_leaves_waits_until_another_one_has_its_last_entry(
        self,
    ) -> None:
        first, second, last = self._whole()
        first.signal(signal.SIGSTOP)
        second.signal(signal.SIGSTOP)
        self.assertTrue(last.add("the-last-one"))
        last.ask_to_leave()
        self.assertFalse(within(3, last.has_ended), self.cluster.logs())
        self.assertFalse(last.add("too-late"))
        first.signal(signal.SIGCONT)
        self.assertTrue(within(6, last.has_ended), self.cluster.logs())
        held = "\n".join(first.entries())
        self.assertIn("ou: the-last-one", held)
        self.assertNotIn("ou: too-late", held)
