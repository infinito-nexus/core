# covers: roles/sys-ctl-mtn-rbac-sync/** tests/unit/*/roles/sys-ctl-mtn-rbac-sync/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-bkp-volume-2-local/files/python/baudolo/maintenance.py roles/svc-db-openldap/files/python/ldap/client.py roles/svc-db-openldap/files/python/ldap/mailbox.py
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from .test_script import LDAP, MAILBOX, load_module


def seed_module():
    """Returns:
    the ``mailbox_seed`` module, loaded the way the RBAC sync script imports it.
    """
    load_module()
    return sys.modules["mailbox_seed"]


class MailboxAdditionsTests(unittest.TestCase):
    def setUp(self):
        self.mod = seed_module()

    def test_an_entry_with_a_primary_address_needs_nothing(self):
        values = {"uid": ["bob"], "mail": ["bob@elsewhere.org"]}

        additions = self.mod.mailbox_additions(
            "uid=bob,ou=users", values, LDAP, MAILBOX
        )

        self.assertEqual(additions, {})

    def test_an_entry_without_mail_gets_its_address_and_the_class(self):
        values = {"uid": ["alice"], "objectclass": ["person"]}

        additions = self.mod.mailbox_additions(
            "uid=alice,ou=users", values, LDAP, MAILBOX
        )

        self.assertEqual(
            additions,
            {"objectClass": ["infinitoMailboxUser"], "mail": ["alice@example.org"]},
        )

    def test_a_class_the_entry_carries_in_any_case_is_not_added_again(self):
        values = {"uid": ["carol"], "objectclass": ["InfinitoMailboxUser"]}

        additions = self.mod.mailbox_additions(
            "uid=carol,ou=users", values, LDAP, MAILBOX
        )

        self.assertEqual(additions, {"mail": ["carol@example.org"]})

    def test_an_entry_without_one_login_is_refused(self):
        values = {"uid": ["david", "davy"]}

        with self.assertRaisesRegex(ValueError, "holds 2 values of uid"):
            self.mod.mailbox_additions("uid=dave,ou=users", values, LDAP, MAILBOX)


class FakeDirectory:
    def __init__(self, pushed=(), bind_code=0, modify_code=0):
        self.pushed = list(pushed)
        self.bind_code = bind_code
        self.modify_code = modify_code
        self.bound = []
        self.followed = []
        self.written = []

    def bind(self, dn, password):
        self.bound.append(dn)
        return self.bind_code

    def follow(self, base, scope, search_filter, attributes):
        self.followed.append((base, attributes))
        yield from self.pushed
        raise sys.modules["ldap_client"].DirectoryError(
            "the directory closed the connection"
        )

    def add_values(self, dn, additions):
        self.written.append((dn, additions))
        return self.modify_code


class WatchMailboxesTests(unittest.TestCase):
    def setUp(self):
        self.mod = seed_module()
        self.errors = sys.modules["ldap_client"].DirectoryError

    def watch(self, listener, writer):
        """Returns:
        what ``watch_mailboxes`` printed to stdout before the directory ended the search.
        """
        stdout = io.StringIO()
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(self.errors),
        ):
            self.mod.watch_mailboxes(listener, writer, LDAP, MAILBOX)
        return stdout.getvalue()

    def test_a_pushed_account_without_mail_is_seeded_through_the_writer(self):
        listener = FakeDirectory(
            [("uid=alice,ou=users", {"uid": ["alice"], "objectclass": ["person"]})]
        )
        writer = FakeDirectory()

        printed = self.watch(listener, writer)

        additions = {
            "objectClass": ["infinitoMailboxUser"],
            "mail": ["alice@example.org"],
        }
        self.assertEqual(writer.written, [("uid=alice,ou=users", additions)])
        self.assertEqual(listener.written, [])
        self.assertIn("CHANGED uid=alice,ou=users", printed)

    def test_a_pushed_account_with_mail_and_a_deleted_one_are_left_alone(self):
        listener = FakeDirectory(
            [
                ("uid=bob,ou=users", {"uid": ["bob"], "mail": ["bob@elsewhere.org"]}),
                ("uid=gone,ou=users", {}),
            ]
        )
        writer = FakeDirectory()

        self.watch(listener, writer)

        self.assertEqual(writer.written, [])

    def test_a_failed_account_does_not_stop_the_watch(self):
        listener = FakeDirectory(
            [
                ("uid=dave,ou=users", {"uid": ["david", "davy"]}),
                ("uid=erin,ou=users", {"uid": ["erin"]}),
            ]
        )
        writer = FakeDirectory()

        self.watch(listener, writer)

        self.assertEqual([dn for dn, _ in writer.written], ["uid=erin,ou=users"])

    def test_both_connections_bind_as_the_seed_account_before_following(self):
        listener = FakeDirectory()
        writer = FakeDirectory()

        self.watch(listener, writer)

        self.assertEqual(listener.bound, [MAILBOX["bind_dn"]])
        self.assertEqual(writer.bound, [MAILBOX["bind_dn"]])
        self.assertEqual(
            listener.followed, [(LDAP["users_dn"], ["uid", "mail", "objectClass"])]
        )

    def test_a_refused_bind_follows_nothing(self):
        listener = FakeDirectory(bind_code=49)
        writer = FakeDirectory()

        with self.assertRaisesRegex(self.errors, "result code 49"):
            self.mod.watch_mailboxes(listener, writer, LDAP, MAILBOX)

        self.assertEqual(listener.followed, [])


class ReadMailboxTests(unittest.TestCase):
    def setUp(self):
        self.mod = seed_module()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name, "mailbox.json")

    def read(self):
        """Returns:
        the result of ``read_mailbox`` on the seed path and what it wrote to stderr.
        """
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            result = self.mod.read_mailbox(self.path)
        return result, stderr.getvalue()

    def test_the_seed_the_deploy_wrote_is_read(self):
        self.path.write_text(json.dumps(MAILBOX), encoding="utf-8")

        self.assertEqual(self.read(), ((MAILBOX, True), ""))

    def test_a_missing_seed_fails_in_one_line(self):
        (mailbox, readable), stderr = self.read()

        self.assertEqual((mailbox, readable), (None, False))
        self.assertEqual(len(stderr.splitlines()), 1)
        self.assertTrue(stderr.startswith("[mailbox] FAILED FileNotFoundError"))


if __name__ == "__main__":
    unittest.main()
