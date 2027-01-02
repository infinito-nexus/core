from __future__ import annotations

import ast
import contextlib
import importlib.util
import io
import json
import types
import unittest
from unittest.mock import patch

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.converge import values
from utils.roles.mapping import ROLE_FILE_META_FORMS, ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT
from .files.test_rbac_teams import FakePretix

ROLE = PROJECT_ROOT / "roles" / "web-app-pretix"
FORMS = ROLE / ROLE_FILE_META_FORMS
SERVICES = ROLE / ROLE_FILE_META_SERVICES
TEAMS_TASKS = ROLE / "tasks" / "utils" / "rbac_teams.yml"
RBAC_SCRIPT = ROLE / "files" / "python" / "rbac_teams.py"
MCP_SCRIPT = ROLE / "files" / "python" / "team_token.py"
LOADER = ROLE / "templates" / "javascript.js.j2"
SHARED_RENDERER = "roles/sys-front-inj-javascript/templates/profile_lock.js.j2"
DRIFT = "tasks/utils/forms/drift.yml"
SINKS = {
    "team_organizers": "PRETIX_TEAM_ORGANIZERS",
    "team_checkin": "PRETIX_TEAM_CHECKIN",
    "team_mcp": "PRETIX_TEAM_MCP",
}
ENFORCED = ("team_organizers", "team_checkin")
EXPECTED = {
    "team_organizers": {
        "all_events": True,
        "all_event_permissions": True,
        "limit_event_permissions": {},
        "all_organizer_permissions": True,
        "limit_organizer_permissions": {},
    },
    "team_checkin": {
        "all_events": True,
        "all_event_permissions": False,
        "limit_event_permissions": {"event.orders:checkin": True},
        "all_organizer_permissions": False,
        "limit_organizer_permissions": {},
    },
    "team_mcp": {
        "all_events": True,
        "all_event_permissions": False,
        "limit_event_permissions": {"event.orders:read": True},
        "all_organizer_permissions": False,
        "limit_organizer_permissions": {},
    },
}


def _forms() -> dict:
    return load_yaml_any(str(FORMS))


def _managed() -> tuple:
    tree = ast.parse(read_text(str(RBAC_SCRIPT)))
    return next(
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(getattr(target, "id", None) == "MANAGED" for target in node.targets)
    )


def _tasks(path) -> list[dict]:
    return DataLoader().load_from_file(str(path), trusted_as_template=True)


def _steps(path) -> list[dict]:
    """Args:
    path: a task file whose blocks hold no condition of their own children.

    Returns:
    the tasks in run order, each block child carrying the condition of its block.
    """
    return [
        {**step, "when": task["when"]} if "block" in task else step
        for task in _tasks(path)
        for step in task.get("block", [task])
    ]


def _render(expression, variables: dict):
    return Templar(loader=DataLoader(), variables=variables).template(expression)


def _application() -> dict:
    services = load_yaml_any(str(SERVICES))
    return {
        "forms": _forms(),
        "services": {
            "sso": {"enabled": True},
            "pretixmcp": {"enabled": True},
            "pretix": {"teams": services["pretix"]["teams"]},
        },
    }


def _include_index(tasks: list[dict], path: str) -> int:
    return next(
        index
        for index, task in enumerate(tasks)
        if path in str(task.get("ansible.builtin.include_tasks", ""))
    )


class FakeMcpPretix:
    def __init__(self) -> None:
        self.teams = []
        self.tokens = []

    def modules(self, organizer: object) -> dict:
        backend = self

        def get_or_create(organizer, name, defaults):
            team = types.SimpleNamespace(organizer=organizer, name=name, **defaults)
            backend.teams.append(team)
            return team, True

        def update_or_create(team, name, defaults):
            backend.tokens.append((team, name))
            return None, True

        entries = {
            "pretix": {},
            "pretix.base": {},
            "pretix.base.models": {
                "Organizer": types.SimpleNamespace(
                    objects=types.SimpleNamespace(
                        order_by=lambda field: types.SimpleNamespace(
                            first=lambda: organizer
                        )
                    )
                )
            },
            "pretix.base.models.organizer": {
                "Team": types.SimpleNamespace(
                    objects=types.SimpleNamespace(get_or_create=get_or_create)
                ),
                "TeamAPIToken": types.SimpleNamespace(
                    objects=types.SimpleNamespace(
                        filter=lambda **_: types.SimpleNamespace(
                            exclude=lambda **_: types.SimpleNamespace(
                                update=lambda **_: 0
                            )
                        ),
                        update_or_create=update_or_create,
                    )
                ),
            },
        }
        out = {}
        for name, attrs in entries.items():
            module = types.ModuleType(name)
            for attr, value in attrs.items():
                setattr(module, attr, value)
            out[name] = module
        return out


def _exec(script, env: dict, modules: dict) -> str:
    spec = importlib.util.spec_from_file_location(script.stem, script)
    module = importlib.util.module_from_spec(spec)
    stdout = io.StringIO()
    with (
        patch.dict("os.environ", env),
        patch.dict("sys.modules", modules),
        contextlib.redirect_stdout(stdout),
    ):
        spec.loader.exec_module(module)
    return stdout.getvalue()


class TestTheFormsFileDeclaresTheManagedTeams(unittest.TestCase):
    def test_the_sso_teams_are_enforced_and_the_mcp_team_is_seeded(self):
        for form in SINKS:
            modes = {spec["mode"] for spec in _forms()[form]["fields"].values()}
            whens = {spec["when"] for spec in _forms()[form]["fields"].values()}
            with self.subTest(form=form):
                if form in ENFORCED:
                    self.assertEqual({"enforced"}, modes)
                    self.assertEqual({"services.sso.enabled"}, whens)
                else:
                    self.assertEqual({"seeded"}, modes)
                    self.assertEqual({"services.pretixmcp.enabled"}, whens)

    def test_the_forms_carry_the_permissions_the_role_wrote_before(self):
        application = _application()
        for form, expected in EXPECTED.items():
            with self.subTest(form=form):
                self.assertEqual(
                    expected, values(form, application["forms"], application, {})
                )


class TestTheConvergeTakesTheTeamsFromTheSinks(unittest.TestCase):
    def test_the_script_writes_every_managed_field_from_the_spec(self):
        backend = FakePretix(["acme"])
        spec = {
            "name": "Organizers (SSO)",
            "group": "/roles/web-app-pretix/organizer",
            "all_events": False,
            "all_event_permissions": True,
            "limit_event_permissions": {},
            "all_organizer_permissions": False,
            "limit_organizer_permissions": {"organizer.teams:write": True},
        }
        _exec(
            RBAC_SCRIPT,
            {
                "RBAC_CLAIM": "groups",
                "RBAC_TEAMS": json.dumps([spec]),
                "ORGANIZER_NAME": "Acme",
                "ORGANIZER_SLUG": "acme",
            },
            backend.modules(),
        )
        team = backend.team("acme", "Organizers (SSO)")
        for key in _managed():
            with self.subTest(field=key):
                self.assertEqual(spec[key], getattr(team, key))

    def test_the_mcp_team_starts_with_the_defaults_of_its_form(self):
        backend = FakeMcpPretix()
        organizer = types.SimpleNamespace(slug="acme")
        defaults = {
            **EXPECTED["team_mcp"],
            "all_events": False,
            "limit_event_permissions": {"event.vouchers:read": True},
        }
        _exec(
            MCP_SCRIPT,
            {
                "TEAM_ORDER": json.dumps(
                    {
                        "organizer": None,
                        "team": "mcp-readonly",
                        "seeded": defaults,
                        "enforced": {},
                        "label": "mcp-upstream",
                    }
                ),
                "TEAM_TOKEN": "synthetic-token-value",
            },
            backend.modules(organizer),
        )
        (team,) = backend.teams
        for key, value in defaults.items():
            with self.subTest(field=key):
                self.assertEqual(value, getattr(team, key))


class TestTheDeployReportsBeforeItConverges(unittest.TestCase):
    def test_the_report_reads_what_the_store_returned(self):
        tasks = _steps(TEAMS_TASKS)
        report = tasks[_include_index(tasks, DRIFT)]
        stored = {"team_checkin": EXPECTED["team_checkin"]}
        for rows, current in (([[json.dumps(stored)]], stored), ([["{}"]], {})):
            with self.subTest(current=current):
                self.assertEqual(
                    current,
                    _render(
                        report["vars"]["forms_drift_current"],
                        {"pretix_teams_stored": {"rows": rows}},
                    ),
                )


if __name__ == "__main__":
    unittest.main()
