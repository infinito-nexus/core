from __future__ import annotations

import io
import json
import os
import runpy
import sys
import unittest
from contextlib import redirect_stdout
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

SCRIPT_PATH = PROJECT_ROOT / "roles/web-app-taiga/files/python/ensure_integration.py"


class Records(list):
    """The part of a Django manager the script uses, over a plain list."""

    def __init__(self, records=(), source=None):
        super().__init__(records)
        self.source = self if source is None else source

    def _matches(self, record, lookups):
        for lookup, wanted in lookups.items():
            path, _, suffix = lookup.partition("__")
            value = getattr(record, path)
            if suffix == "in":
                matched = value in wanted
            elif suffix:
                matched = wanted in value
            else:
                matched = value == wanted
            if not matched:
                return False
        return True

    def filter(self, **lookups):
        return Records(
            [r for r in self if self._matches(r, lookups)], source=self.source
        )

    def exclude(self, **lookups):
        return Records(
            [r for r in self if not self._matches(r, lookups)], source=self.source
        )

    def exists(self):
        return bool(self)

    def get(self, **lookups):
        [record] = self.filter(**lookups)
        return record

    def delete(self):
        for record in self:
            self.source.remove(record)

    def get_or_create(self, defaults, **key):
        found = self.filter(**key)
        if found:
            return found[0], False
        record = SimpleNamespace(
            **{
                "id": len(self) + 1,
                "save": lambda: None,
                "auth_data": [],
                "password": "",
                **defaults,
            },
            **{name: value for name, value in key.items() if name != "id"},
        )
        record.id = key.get("id", record.id)
        self.append(record)
        return record, True


def named(*slugs: str) -> dict[str, dict]:
    """Name projects that have to exist already.

    Args:
        slugs: slug of every project.
    """
    return {slug: {} for slug in slugs}


def person(number: int, email: str, **changes) -> SimpleNamespace:
    """Build one Taiga account that signs in through the realm.

    Args:
        number: id of the account.
        email: address of the account.
        changes: fields that differ from an active account with a confirmed address.
    """
    fields = {"is_active": True, "verified_email": True, "auth_data": ["oidc"]}
    return SimpleNamespace(
        **{
            "id": number,
            "username": f"person-{number}",
            "email": email,
            **fields,
            **changes,
        }
    )


class TestEnsureIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.garden = SimpleNamespace(slug="garden")
        self.kitchen = SimpleNamespace(slug="kitchen")
        self.tables = {
            "projects.Project": Records([self.garden, self.kitchen]),
            "users.User": Records(),
        }
        self.order = {
            "account": {
                "username": "sync",
                "email": "sync@example.org",
                "full_name": "Sync",
            },
            "application": {
                "id": "sync",
                "name": "Sync",
                "next_url": "https://engine.example",
            },
            "token": "t" * 64,
            "role": {"slug": "sync", "name": "Sync", "permissions": ["view_us"]},
            "projects": named("garden"),
            "owner": "administrator",
            "webhook": {
                "name": "Sync",
                "url": "https://engine.example/hooks/a-b",
                "key": "k",
            },
            "people": [],
        }

    def _table(self, label: str) -> Records:
        return self.tables.setdefault(label, Records())

    def _run(self, **changes) -> dict:
        def model(label):
            def build(**fields):
                record = SimpleNamespace(**fields)
                record.save = lambda: self._table(label).append(record)
                return record

            build.objects = self._table(label)
            return build

        def set_base_permissions(project):
            project.anon_permissions = [] if project.is_private else ["view_project"]

        apps = ModuleType("django.apps")
        apps.apps = SimpleNamespace(get_model=model)
        services = ModuleType("taiga.permissions.services")
        services.set_base_permissions_for_project = set_base_permissions
        modules = {
            "django": ModuleType("django"),
            "django.apps": apps,
            "taiga": ModuleType("taiga"),
            "taiga.permissions": ModuleType("taiga.permissions"),
            "taiga.permissions.services": services,
        }
        output = io.StringIO()
        with (
            patch.dict(
                os.environ,
                {"TAIGA_INTEGRATION": json.dumps({**self.order, **changes})},
                clear=True,
            ),
            patch.dict(sys.modules, modules),
            redirect_stdout(output),
        ):
            runpy.run_path(str(SCRIPT_PATH), run_name="__main__")
        return json.loads(output.getvalue().splitlines()[-1])

    def test_a_first_run_makes_the_account_a_plain_member_of_the_named_project(
        self,
    ) -> None:
        self.assertTrue(self._run()["changed"])
        [member] = self._table("projects.Membership")
        self.assertIs(member.project, self.garden)
        self.assertFalse(member.is_admin)
        self.assertEqual(member.role.permissions, ["view_us"])
        self.assertFalse(member.user.is_superuser)
        self.assertEqual(
            [token.token for token in self._table("external_apps.ApplicationToken")],
            ["t" * 64],
        )

    def test_a_second_run_changes_nothing(self) -> None:
        self._run()
        self.assertFalse(self._run()["changed"])

    def test_an_account_somebody_made_an_administrator_loses_the_flag(self) -> None:
        self._run()
        self._table("users.User")[0].is_superuser = True
        self._table("projects.Membership")[0].is_admin = True
        self.assertTrue(self._run()["changed"])
        self.assertFalse(self._table("users.User")[0].is_superuser)
        self.assertFalse(self._table("projects.Membership")[0].is_admin)

    def test_a_project_that_is_no_longer_named_is_left(self) -> None:
        self._run(projects=named("garden", "kitchen"))
        foreign = SimpleNamespace(
            project=self.kitchen, name="Mine", url="https://other.example"
        )
        self._table("webhooks.Webhook").append(foreign)
        self._run()
        self.assertEqual(
            [member.project.slug for member in self._table("projects.Membership")],
            ["garden"],
        )
        self.assertEqual(
            [hook.name for hook in self._table("webhooks.Webhook")], ["Sync", "Mine"]
        )

    def test_the_account_of_a_person_is_never_taken_over(self) -> None:
        owner = person(1, "administrator@example.org", username="administrator")
        for password, sign_ins in (("a hash", []), ("", ["oidc"]), ("", [])):
            with self.subTest(password=password, sign_ins=sign_ins):
                theirs = person(
                    2,
                    "dora@example.org",
                    username="sync",
                    password=password,
                    full_name="Dora",
                    lang="de",
                    is_staff=False,
                    is_superuser=False,
                    accepted_terms=True,
                    read_new_terms=True,
                    save=lambda: None,
                )
                self.tables = {
                    "projects.Project": Records([self.garden]),
                    "users.User": Records([owner, theirs]),
                    "users.AuthData": Records(
                        SimpleNamespace(user=theirs, key=key) for key in sign_ins
                    ),
                }
                with self.assertRaisesRegex(
                    SystemExit, "the account sync belongs to a person"
                ):
                    self._run(projects={"garden": {}, "trial": {"name": "Trial"}})
                self.assertEqual(theirs.email, "dora@example.org")
                self.assertEqual(self._table("projects.Project"), [self.garden])
                self.assertEqual(self._table("external_apps.ApplicationToken"), [])
                self.assertEqual(self._table("projects.Membership"), [])

    def test_its_own_account_is_known_by_its_token_or_its_address(self) -> None:
        self._run()
        moved = {**self.order["account"], "email": "engine@example.org"}
        self.assertTrue(self._run(account=moved)["changed"])
        [account] = self._table("users.User")
        self.assertEqual(account.email, "engine@example.org")
        self._table("external_apps.ApplicationToken").clear()
        self.assertTrue(self._run(account=moved)["changed"])
        self.assertEqual(len(self._table("external_apps.ApplicationToken")), 1)

    def test_a_new_token_replaces_the_former_one(self) -> None:
        self._run()
        self.assertTrue(self._run(token="u" * 64)["changed"])
        self.assertEqual(
            [token.token for token in self._table("external_apps.ApplicationToken")],
            ["u" * 64],
        )

    def test_an_unknown_project_stops_the_run_before_it_writes(self) -> None:
        with self.assertRaisesRegex(SystemExit, "nowhere"):
            self._run(projects=named("garden", "nowhere"))
        self.assertEqual(self._table("users.User"), [])

    def test_a_missing_project_with_a_name_is_made_once(self) -> None:
        owner = person(1, "administrator@example.org", username="administrator")
        self._table("users.User").append(owner)
        trial = {"trial": {"name": "Trial"}}
        self.assertTrue(self._run(projects=trial)["changed"])
        self.assertFalse(self._run(projects=trial)["changed"])
        project = self._table("projects.Project").get(slug="trial")
        self.assertIs(project.owner, owner)
        self.assertTrue(project.is_private)
        self.assertTrue(project.is_epics_activated)
        self.assertEqual(project.anon_permissions, [])

    def test_only_a_public_project_can_be_read_by_everybody(self) -> None:
        self._table("users.User").append(
            person(1, "administrator@example.org", username="administrator")
        )
        self._run(projects={"trial": {"name": "Trial", "public": True}})
        project = self._table("projects.Project").get(slug="trial")
        self.assertFalse(project.is_private)
        self.assertEqual(project.anon_permissions, ["view_project"])

    def test_a_person_needs_a_confirmed_address_on_both_sides(self) -> None:
        self._table("users.User").extend(
            [
                person(11, "Anna@example.org"),
                person(12, "bert@example.org"),
                person(13, "carl@example.org", verified_email=False),
                person(14, "dora@example.org", auth_data=[]),
                person(15, "emil@example.org", is_active=False),
            ]
        )
        realm = [
            {
                "username": name,
                "email": f"{name}@example.org",
                "emailVerified": name != "bert",
            }
            for name in ("anna", "bert", "carl", "dora", "emil")
        ]
        self.assertEqual(self._run(people=realm)["people"], {"anna": 11})
