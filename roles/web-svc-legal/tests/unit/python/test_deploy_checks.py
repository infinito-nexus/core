# covers: roles/web-svc-legal/tasks/00_core.yml roles/web-svc-legal/vars/main.yml plugins/lookup/legal_without_declaration.py utils/legal/**
from __future__ import annotations

import unittest
import unittest.mock as mock
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from plugins.lookup.legal_without_declaration import LookupModule as Silent
from tests.unit.python.utils.legal._fixtures import applications
from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-svc-legal"
MATOMO = "web-app-matomo"


class _Answers(LookupBase):
    def __init__(self, answers: dict[tuple, Any]) -> None:
        """
        Args:
            answers: the terms of a lookup mapped to what it returns.
        """
        super().__init__()
        self.answers = answers

    def run(self, terms, variables=None, **kwargs):
        return [self.answers[tuple(terms)]]


def _checks(
    config: dict[tuple, Any], apps: dict[str, Any], deployed: list[str]
) -> tuple[bool, str]:
    """Run the deploy checks of the role that need no model gateway.

    Args:
        config: the terms of ``lookup('config', ...)`` mapped to their value.
        apps: the merged ``applications`` tree.
        deployed: the roles of the host.

    Returns:
        Whether the assert on the statistics holds, and the message on silent
        roles, empty while the deploy skips it.
    """
    loader = DataLoader()
    variables = loader.load_from_file(
        str(ROLE / ROLE_FILE_VARS_MAIN), trusted_as_template=True
    )
    tasks = loader.load_from_file(
        str(ROLE / "tasks" / "00_core.yml"), trusted_as_template=True
    )
    templar = Templar(loader=loader, variables={**variables, "group_names": deployed})
    stubs = {
        "config": _Answers(config),
        "applications": _Answers({(): apps}),
        "legal_without_declaration": Silent(loader=loader, templar=templar),
    }
    original = lookup_loader.get

    def get(name, *args, **kwargs):
        return stubs.get(name) or original(name, *args, **kwargs)

    asked = next(
        task["ansible.builtin.assert"]
        for task in tasks
        if "LEGAL_STATISTICS_UNASKED" in str(task.get("ansible.builtin.assert"))
    )
    silent = next(task for task in tasks if "LEGAL_SILENT_ROLES" in str(task))
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        holds = templar.evaluate_conditional(asked["that"])
        said = (
            templar.template(silent["ansible.builtin.debug"]["msg"])
            if templar.evaluate_conditional(silent["when"])
            else ""
        )
    return holds, said


def _statistics_allowed(
    deployed: list[str], before: str, popup: bool, after: str = "anonymous"
) -> bool:
    config = {
        (MATOMO, "services.matomo.tracking"): {
            "before_consent": before,
            "after_consent": after,
        },
        ("web-svc-legal", "services.legal.popup"): popup,
    }
    return _checks(config, applications(), deployed)[0]


class _Handed(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [kwargs["popup"]]


def _window_the_pages_know(popup: bool) -> bool:
    loader = DataLoader()
    variables = loader.load_from_file(
        str(ROLE / ROLE_FILE_VARS_MAIN), trusted_as_template=True
    )
    known = {"group_names": [], "service_provider": {}, "LEGAL_AI_GATEWAY": {}}
    templar = Templar(loader=loader, variables={**variables, **known})
    stubs = {
        "config": _Answers({("web-svc-legal", "services.legal.popup"): popup}),
        "applications": _Answers({(): applications()}),
        "domains": _Answers({(): {}}),
        "legal_pages": _Handed(),
    }
    with mock.patch.object(
        lookup_loader, "get", side_effect=lambda name, *_, **__: stubs[name]
    ):
        return templar.template(variables["LEGAL_DOCUMENTS"])


class TestDeployChecks(unittest.TestCase):
    def test_the_pages_learn_whether_the_window_asks(self) -> None:
        for popup in (True, False):
            with self.subTest(popup=popup):
                self.assertIs(_window_the_pages_know(popup), popup)

    def test_full_statistics_before_consent_need_the_popup(self) -> None:
        self.assertFalse(_statistics_allowed([MATOMO], "full", popup=False))
        for deployed, before, popup in (
            ([MATOMO], "full", True),
            ([MATOMO], "anonymous", False),
            ([MATOMO], "none", False),
            ([], "full", False),
        ):
            with self.subTest(deployed=deployed, before=before, popup=popup):
                self.assertTrue(_statistics_allowed(deployed, before, popup))

    def test_full_statistics_before_and_after_consent_are_refused(self) -> None:
        self.assertFalse(_statistics_allowed([MATOMO], "full", True, after="full"))
        self.assertTrue(_statistics_allowed([MATOMO], "none", True, after="full"))
        self.assertTrue(_statistics_allowed([], "full", True, after="full"))

    def test_the_deploy_names_a_role_without_a_declaration(self) -> None:
        apps = applications()
        self.assertEqual(_checks({}, apps, ["web-app-gitea"])[1], "")
        apps["web-app-foreign"] = {"services": {}}
        said = _checks({}, apps, ["web-app-gitea", "web-app-foreign"])[1]
        self.assertIn("web-app-foreign", said)
        self.assertNotIn("web-app-gitea", said)


if __name__ == "__main__":
    unittest.main()
