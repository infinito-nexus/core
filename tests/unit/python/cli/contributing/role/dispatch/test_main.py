# covers: cli/contributing/role/dispatch/__main__.py
from __future__ import annotations

import contextlib
import io
import unittest
import unittest.mock as mock

from cli.contributing.role.dispatch import __main__ as cli

VERSION = "v18.0.0"
COMMIT = "a" * 40


class Recorder:
    def __init__(self) -> None:
        self.posted: list[tuple[str, object]] = []

    def post(self, path: str, body: object) -> object:
        self.posted.append((path, body))
        return None


class TestDispatch(unittest.TestCase):
    def test_only_role_repositories_receive_the_release_event(self):
        role, product = Recorder(), Recorder()
        sent = cli.dispatch(
            {"a/i8-role-notes": role, "a/product": product}, VERSION, COMMIT
        )
        self.assertEqual((["a/i8-role-notes"], []), (sent, product.posted))
        path, body = role.posted[0]
        self.assertEqual(
            ("repos/a/i8-role-notes/dispatches", cli.EVENT, VERSION, COMMIT),
            (
                path,
                body["event_type"],
                body["client_payload"]["version"],
                body["client_payload"]["commit"],
            ),
        )

    def test_without_the_app_secrets_nothing_is_sent(self):
        with (
            mock.patch.dict("os.environ", {}, clear=True),
            mock.patch.object(cli, "installed_repositories") as listing,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            code = cli.main(["--version", VERSION, "--commit", COMMIT])
        self.assertEqual((1, False), (code, listing.called))


if __name__ == "__main__":
    unittest.main()
