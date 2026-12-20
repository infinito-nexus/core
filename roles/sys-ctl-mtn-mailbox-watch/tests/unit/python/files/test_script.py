# covers: roles/sys-ctl-mtn-mailbox-watch/** roles/sys-ctl-mtn-mailbox-watch/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-db-openldap/files/python/ldap/client.py roles/svc-db-openldap/files/python/ldap/mailbox.py roles/sys-ctl-mtn-rbac-sync/files/python/mailbox_seed.py
import contextlib
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

from utils.cache.files import read_text

from . import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "roles"
    / "sys-ctl-mtn-mailbox-watch"
    / "files"
    / "python"
    / "script.py"
)
LDAP_MODULES_DIR = PROJECT_ROOT / "roles/svc-db-openldap/files/python/ldap"
DEPLOYED_MODULES = {
    "ldap_client": LDAP_MODULES_DIR / "client.py",
    "ldap_mailbox": LDAP_MODULES_DIR / "mailbox.py",
    "mailbox_seed": PROJECT_ROOT
    / "roles/sys-ctl-mtn-rbac-sync/files/python/mailbox_seed.py",
}
LDAP = {
    "uri": "ldapi://%2Frun%2Fldapi",
    "users_dn": "ou=users,dc=example,dc=org",
    "attributes": {"id": "uid", "mail": "mail"},
}
MAILBOX = {
    "bind_dn": "cn=administrator,dc=example,dc=org",
    "bind_password": "s3cr3t-bind",
    "domain": "example.org",
    "object_class": "infinitoMailboxUser",
}
ALICE_DN = "uid=alice,ou=users,dc=example,dc=org"


def load_module():
    for name, path in DEPLOYED_MODULES.items():
        if name not in sys.modules:
            sys.modules[name] = types.ModuleType(name)
            exec(
                compile(read_text(str(path)), str(path), "exec"),
                sys.modules[name].__dict__,
            )
    module = types.ModuleType("mailbox_watch_script")
    exec(compile(read_text(str(SCRIPT)), str(SCRIPT), "exec"), module.__dict__)
    return module


class StoppedError(Exception):
    pass


class FakeDirectory:
    def __init__(self, pushed):
        self.pushed = pushed
        self.written = []
        self.closed = False

    def bind(self, dn, password):
        return 0

    def follow(self, base, scope, search_filter, attributes):
        yield from self.pushed
        raise sys.modules["ldap_client"].DirectoryError(
            "the directory closed the connection"
        )

    def add_values(self, dn, additions):
        self.written.append((dn, additions))
        return 0

    def close(self):
        self.closed = True


class Directory:
    """Hands out one ``FakeDirectory`` per connect, or raises the given errors in turn.

    Args:
        outcomes: per connect a ``FakeDirectory`` to return or an exception to raise.
    """

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.uris = []

    def __call__(self, uri):
        self.uris.append(uri)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class WatchOnceTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self.client = sys.modules["ldap_client"]
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.write("config.json", {"ldap": LDAP})

    def write(self, name, content):
        (self.directory / name).write_text(json.dumps(content), encoding="utf-8")

    def watch(self, connect):
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return self.mod.watch_once(self.directory, connect)

    def test_an_applied_layout_seeds_the_pushed_account_and_closes_both_connections(
        self,
    ):
        self.write("mailbox.json", MAILBOX)
        listener = FakeDirectory([(ALICE_DN, {"uid": ["alice"]})])
        writer = FakeDirectory([])

        reason = self.watch(Directory(listener, writer))

        self.assertEqual([dn for dn, _ in writer.written], [ALICE_DN])
        self.assertTrue(listener.closed and writer.closed)
        self.assertIn("closed the connection", reason)

    def test_without_the_mailbox_layout_nothing_connects(self):
        connect = Directory()

        reason = self.watch(connect)

        self.assertEqual(reason, "the mailbox layout is not applied")
        self.assertEqual(connect.uris, [])

    def test_without_a_directory_nothing_connects(self):
        self.write("config.json", {"ldap": None})
        self.write("mailbox.json", MAILBOX)
        connect = Directory()

        self.assertEqual(self.watch(connect), "no directory is deployed")
        self.assertEqual(connect.uris, [])

    def test_a_node_without_the_socket_waits_instead_of_failing(self):
        self.write("mailbox.json", MAILBOX)
        missing = self.client.SocketMissingError("no directory socket at /run/ldapi")

        reason = self.watch(Directory(missing))

        self.assertTrue(reason.startswith("SocketMissingError"))

    def test_a_failed_writer_connect_still_closes_the_listener(self):
        self.write("mailbox.json", MAILBOX)
        listener = FakeDirectory([])

        reason = self.watch(Directory(listener, ConnectionRefusedError("refused")))

        self.assertTrue(listener.closed)
        self.assertTrue(reason.startswith("ConnectionRefusedError"))


class MainTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        (self.directory / "config.json").write_text(
            json.dumps({"ldap": LDAP}), encoding="utf-8"
        )

    def run_main(self, connect, rounds):
        """Returns:
        the lines ``main`` printed and the pauses it took until its ``rounds``-th pause.
        """
        pauses = []

        def sleep(seconds):
            pauses.append(seconds)
            if len(pauses) == rounds:
                raise StoppedError

        stdout = io.StringIO()
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(StoppedError),
        ):
            self.mod.main(
                ["--directory", str(self.directory), "--retry-seconds", "2"],
                connect,
                sleep,
            )
        return stdout.getvalue().splitlines(), pauses

    def test_an_unchanged_reason_is_reported_once_and_retried(self):
        lines, pauses = self.run_main(Directory(), 3)

        self.assertEqual(lines, ["[mailbox] WAITING the mailbox layout is not applied"])
        self.assertEqual(pauses, [2.0, 2.0, 2.0])

    def test_a_layout_applied_while_waiting_is_followed_at_the_next_try(self):
        listener = FakeDirectory([(ALICE_DN, {"uid": ["alice"]})])
        writer = FakeDirectory([])
        connect = Directory(listener, writer)

        self.run_main(connect, 1)
        self.assertEqual(connect.uris, [])
        (self.directory / "mailbox.json").write_text(
            json.dumps(MAILBOX), encoding="utf-8"
        )
        self.run_main(connect, 1)

        self.assertEqual(connect.uris, [LDAP["uri"], LDAP["uri"]])
        self.assertEqual([dn for dn, _ in writer.written], [ALICE_DN])


if __name__ == "__main__":
    unittest.main()
