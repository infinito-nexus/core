from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

RBAC_TASKS = PROJECT_ROOT / "roles/web-app-matomo/tasks/10_rbac.yml"
CREATED = "[web-app-matomo] CHANGED created dave"
REFUSED = (
    "[web-app-matomo] REFUSED carol its e-mail address belongs to the Matomo "
    "account other"
)


def _reported(lines: list[str]) -> list[str] | None:
    """
    Args:
        lines: what the deploy-time run of the hook printed.

    Returns:
        the refusals the deploy shows, None when the report is skipped.
    """
    report = next(
        task
        for task in load_yaml_any(str(RBAC_TASKS))
        if "ansible.builtin.debug" in task
    )
    templar = Templar(
        loader=DataLoader(),
        variables={
            "MATOMO_OIDC_ENABLED": True,
            "rbac_sync_run": {"stdout_lines": lines},
            "matomo_rbac_refusals": _trust_as_template(
                report["vars"]["matomo_rbac_refusals"]
            ),
        },
    )
    if not all(
        templar.template(_trust_as_template("{{ (" + condition + ") | bool }}"))
        for condition in report["when"]
    ):
        return None
    message = templar.template(
        _trust_as_template(report["ansible.builtin.debug"]["msg"])
    )
    return message[1:]


class TestRefusedMembers(unittest.TestCase):
    def test_the_deploy_names_each_refused_member_and_nothing_else(self):
        self.assertEqual([REFUSED], _reported([CREATED, REFUSED]))

    def test_a_run_that_refused_nobody_reports_nothing(self):
        self.assertIsNone(_reported(["[web-app-matomo] UNCHANGED"]))

    def test_an_account_named_like_the_marker_is_no_refusal(self):
        self.assertIsNone(_reported(["[web-app-matomo] CHANGED created UNREFUSED "]))


if __name__ == "__main__":
    unittest.main()
