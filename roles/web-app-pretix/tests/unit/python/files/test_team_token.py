from __future__ import annotations

import contextlib
import io
import json
import runpy
import types
import unittest
from unittest.mock import patch

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-pretix/files/python/team_token.py"
RIGHTS = {
    "all_events": True,
    "all_event_permissions": False,
    "limit_event_permissions": {"event.orders:read": True},
}
ORDER = {
    "organizer": "club",
    "team": "sync",
    "seeded": {},
    "enforced": RIGHTS,
    "label": "sync",
}


class Rows:
    def __init__(self, rows: list) -> None:
        self.rows = rows

    def filter(self, slug: str) -> Rows:
        return Rows([row for row in self.rows if row.slug == slug])

    def order_by(self, field: str) -> Rows:
        return Rows(sorted(self.rows, key=lambda row: getattr(row, field)))

    def first(self) -> object | None:
        return self.rows[0] if self.rows else None


class Tokens:
    def __init__(self, rows: dict) -> None:
        self.rows = rows

    def filter(self, token: str) -> Tokens:
        return Tokens(
            {key: row for key, row in self.rows.items() if row["token"] == token}
        )

    def exclude(self, team: Team, name: str) -> Tokens:
        own = (team.slug, team.name, name)
        return Tokens({key: row for key, row in self.rows.items() if key != own})

    def update(self, **values) -> int:
        for row in self.rows.values():
            row.update(values)
        return len(self.rows)


class Team(types.SimpleNamespace):
    def save(self) -> None:
        self.saved = {key: getattr(self, key) for key in RIGHTS}


class FakePretix:
    """The teams and tokens of an installation with the given organizers."""

    def __init__(self, *slugs: str) -> None:
        self.organizers = Rows([types.SimpleNamespace(slug=slug) for slug in slugs])
        self.teams = {}
        self.tokens = {}

    def get_or_create(self, organizer, name, defaults) -> tuple:
        key = (organizer.slug, name)
        created = key not in self.teams
        if created:
            self.teams[key] = Team(slug=organizer.slug, name=name, **defaults)
        return self.teams[key], created

    def update_or_create(self, team, name, defaults) -> tuple:
        key = (team.slug, team.name, name)
        created = key not in self.tokens
        self.tokens[key] = defaults
        return defaults, created

    def run(self, **changes) -> str:
        """Args:
        changes: what differs from the usual order.

        Returns:
        The result the task reads.
        """
        managers = {
            "Team": types.SimpleNamespace(get_or_create=self.get_or_create),
            "TeamAPIToken": types.SimpleNamespace(
                filter=Tokens(self.tokens).filter,
                update_or_create=self.update_or_create,
            ),
        }
        models = types.ModuleType("pretix.base.models")
        models.Organizer = types.SimpleNamespace(objects=self.organizers)
        organizer = types.ModuleType("pretix.base.models.organizer")
        for name, manager in managers.items():
            setattr(organizer, name, types.SimpleNamespace(objects=manager))
        modules = {
            "pretix": types.ModuleType("pretix"),
            "pretix.base": types.ModuleType("pretix.base"),
            models.__name__: models,
            organizer.__name__: organizer,
        }
        env = {"TEAM_ORDER": json.dumps({**ORDER, **changes}), "TEAM_TOKEN": "value"}
        out = io.StringIO()
        with (
            patch.dict("os.environ", env),
            patch.dict("sys.modules", modules),
            contextlib.redirect_stdout(out),
        ):
            runpy.run_path(str(SCRIPT))
        return out.getvalue().strip().removeprefix("PRETIX_RESULT=")


class TestTeamToken(unittest.TestCase):
    def setUp(self) -> None:
        self.pretix = FakePretix("theatre", "club")

    def test_only_the_named_organizer_gets_the_team_and_its_token(self) -> None:
        self.assertEqual("CHANGED", self.pretix.run())

        self.assertEqual([("club", "sync")], list(self.pretix.teams))
        self.assertEqual(
            {("club", "sync", "sync"): {"token": "value", "active": True}},
            self.pretix.tokens,
        )

    def test_a_second_run_changes_nothing(self) -> None:
        self.pretix.run()

        self.assertEqual("UNCHANGED", self.pretix.run())

    def test_only_the_organizer_named_last_is_reached_with_the_token(self) -> None:
        self.pretix.run(organizer="theatre")

        self.assertEqual("CHANGED", self.pretix.run(organizer="club"))

        former = self.pretix.tokens["theatre", "sync", "sync"]
        self.assertEqual((False, False), (former["token"] == "value", former["active"]))
        self.assertEqual(
            {"token": "value", "active": True},
            self.pretix.tokens["club", "sync", "sync"],
        )
        self.assertEqual("UNCHANGED", self.pretix.run(organizer="club"))

    def test_rights_somebody_added_by_hand_are_taken_back(self) -> None:
        self.pretix.run()
        team = self.pretix.teams["club", "sync"]
        team.all_event_permissions = True

        self.assertEqual("CHANGED", self.pretix.run())

        self.assertEqual(RIGHTS, team.saved)

    def test_seeded_rights_stay_as_somebody_changed_them(self) -> None:
        self.pretix.run(seeded=RIGHTS, enforced={})
        team = self.pretix.teams["club", "sync"]
        team.all_events = False

        self.assertEqual("UNCHANGED", self.pretix.run(seeded=RIGHTS, enforced={}))

        self.assertFalse(team.all_events)

    def test_an_unknown_organizer_is_reported_and_gets_nothing(self) -> None:
        self.assertEqual("MISSING", self.pretix.run(organizer="nowhere"))

        self.assertEqual({}, self.pretix.teams)

    def test_without_a_name_the_first_organizer_gets_the_token(self) -> None:
        self.assertEqual("CHANGED", self.pretix.run(organizer=None))

        self.assertEqual([("club", "sync")], list(self.pretix.teams))

    def test_without_a_name_and_without_an_organizer_nothing_happens(self) -> None:
        self.assertEqual("UNCHANGED", FakePretix().run(organizer=None))


if __name__ == "__main__":
    unittest.main()
