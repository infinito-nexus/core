# covers: roles/web-app-keycloak/files/python/** roles/web-app-semaphore/files/contract/memberships/**
from __future__ import annotations

import io
import json
import sys
import threading
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT, read_text

sys.path.insert(0, str(PROJECT_ROOT / "roles/web-app-keycloak/files/python"))
sys.path.insert(0, str(PROJECT_ROOT / "roles/web-app-keycloak/files/python/workspace"))

import memberships
import organization
from keycloak_admin import KeycloakHTTPError

from .test_members import (
    ALICE,
    BOB,
    CAROL,
    KEY,
    NEW_WS,
    OTHER_WS,
    TWICE_WS,
    WS,
    Harness,
)

if TYPE_CHECKING:
    from ._workspace_fake import FakeKeycloak

CONTRACT = PROJECT_ROOT / "roles/web-app-semaphore/files/contract/memberships"
UNAUTHORIZED = 401


def many(count: int) -> list[str]:
    """
    Args:
        count: how many workspace ids to build.

    Returns:
        That many different lowercase UUIDs.
    """
    return [f"00000000-0000-4000-8000-{number:012x}" for number in range(count)]


class SharedKeycloak:
    """
    Args:
        kc: the fake Keycloak, whose state several readers take turns on.
    """

    def __init__(self, kc: FakeKeycloak) -> None:
        self.kc = kc
        self.turn = threading.Lock()

    def call(self, *args: object, **kwargs: object) -> tuple[object, str]:
        with self.turn:
            return self.kc.call(*args, **kwargs)


class MembershipsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.harness = Harness()
        self.addCleanup(self.harness.dir.cleanup)

    def ask(self, value: str, client: object = None) -> tuple[int, list[str], str]:
        """
        Args:
            value: WORKSPACES.
            client: the Keycloak client, the harness's own by default.

        Returns:
            The exit status, the output lines and standard error of one run.
        """
        client = client or SharedKeycloak(self.harness.kc)
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(memberships, "service_account", return_value=client),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            status = memberships.main({"WORKSPACES": value})
        return status, out.getvalue().splitlines(), err.getvalue()

    def fill(self) -> None:
        self.harness.task("add", WORKSPACE_MEMBER=ALICE)
        self.harness.member(BOB, "Operator")
        self.harness.task("invite", INVITE_KEY=KEY)

    def test_the_example_question_gets_the_example_answer(self) -> None:
        self.fill()
        question = json.loads(read_text(str(CONTRACT / "question.json")))
        status, lines, _ = self.ask(json.loads(question["environment"])["WORKSPACES"])
        self.assertEqual(status, 0)
        self.assertEqual(lines, read_text(str(CONTRACT / "answer.jsonl")).splitlines())

    def test_a_line_equals_the_line_of_the_single_listing(self) -> None:
        self.fill()
        _, single = self.harness.task("list")
        _, lines, _ = self.ask(f"{OTHER_WS},{WS}")
        self.assertEqual(lines[1], single[-1])

    def test_a_member_of_one_workspace_shows_in_no_other(self) -> None:
        self.fill()
        self.harness.member(CAROL, "Viewer")
        _, lines, _ = self.ask(f"{WS},{OTHER_WS}")
        self.assertIn(CAROL, lines[0])
        self.assertEqual(json.loads(lines[1])["members"], [])

    def test_a_broken_workspace_takes_no_answer_from_the_others(self) -> None:
        status, lines, error = self.ask(f"{TWICE_WS},{WS}")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(lines[0]), {"workspace": TWICE_WS, "failed": True})
        self.assertEqual(json.loads(lines[1])["workspace"], WS)
        self.assertIn(TWICE_WS, error)

    def test_a_run_without_any_answer_fails(self) -> None:
        client = mock.Mock()
        client.call.side_effect = KeycloakHTTPError("GET", "", UNAUTHORIZED)
        status, lines, _ = self.ask(f"{WS},{OTHER_WS}", client)
        self.assertEqual(status, 1)
        self.assertEqual(
            json.loads(lines[-1]),
            {"workspaces": 2, "answered": 0, "absent": 0, "failed": 2},
        )

    def test_every_workspace_of_a_long_list_is_answered_in_order(self) -> None:
        ids = many(memberships.MOST)
        organization.apply(self.harness.kc, ids[-1], "workspaces")
        status, lines, _ = self.ask(",".join(ids))
        self.assertEqual(status, 0)
        self.assertEqual([json.loads(line)["workspace"] for line in lines[:-1]], ids)
        self.assertEqual(
            json.loads(lines[-1]),
            {
                "workspaces": len(ids),
                "answered": 1,
                "absent": len(ids) - 1,
                "failed": 0,
            },
        )

    def test_a_malformed_list_is_refused_before_any_call(self) -> None:
        cases = {
            "": "",
            f"{WS},": "",
            f"{WS},{WS}": "WORKSPACES names a workspace twice",
            WS.upper(): "",
            f"{WS},../clients": "",
            ",".join(many(memberships.MOST + 1)): "WORKSPACES names more than",
        }
        before = len(self.harness.kc.reads)
        for value, reason in cases.items():
            with self.subTest(value[:60]):
                status, lines, error = self.ask(value)
                self.assertEqual((status, lines), (1, []))
                self.assertIn(f"memberships.py: failed {reason}", error)
        self.assertEqual(len(self.harness.kc.reads), before)

    def test_a_run_changes_nothing(self) -> None:
        self.fill()
        before, writes = self.harness.snapshot(), len(self.harness.kc.writes)
        self.ask(f"{WS},{OTHER_WS},{NEW_WS},{TWICE_WS}")
        self.assertEqual(self.harness.snapshot(), before)
        self.assertEqual(len(self.harness.kc.writes), writes)


if __name__ == "__main__":
    unittest.main()
