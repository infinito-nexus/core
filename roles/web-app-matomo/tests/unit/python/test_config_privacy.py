from __future__ import annotations

import json
import unittest
from urllib.parse import parse_qs

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles" / "web-app-matomo" / "tasks" / "07_config.yml"
FRESH = {
    "useAnonymizedIpForVisitEnrichment": False,
    "ipAddressMaskLength": 2,
    "ipAnonymizerEnabled": True,
    "forceCookielessTracking": False,
    "anonymizeUserId": False,
    "anonymizeOrderId": False,
    "anonymizeReferrer": "",
    "randomizeConfigId": False,
}


def _render(expression: str, stored: dict, task: dict):
    return Templar(
        loader=DataLoader(),
        variables={
            "MATOMO_IP_MASK_BYTES": 2,
            "MATOMO_ADMIN_PASSWORD": "secret",
            "matomo_token_value": "token",
            "matomo_privacy_stored": {"stdout": json.dumps(stored)},
            **{key: _trust_as_template(value) for key, value in task["vars"].items()},
        },
    ).template(_trust_as_template(expression))


def _task() -> dict:
    return next(
        task
        for entry in load_yaml_any(str(TASKS), default_if_missing=[])
        for task in entry.get("block", [])
        if "setAnonymizeIpSettings"
        in task.get("ansible.builtin.shell", {}).get("stdin", "")
    )


def _body(**stored) -> dict[str, str]:
    task = _task()
    rendered = _render(
        task["ansible.builtin.shell"]["stdin"], {**FRESH, **stored}, task
    )
    return {
        key: values[0]
        for key, values in parse_qs(rendered, keep_blank_values=True).items()
    }


def _masked(**stored) -> bool:
    return _render("{{ matomo_ip_masked | bool }}", {**FRESH, **stored}, _task())


class TestPrivacySettings(unittest.TestCase):
    def test_the_settings_an_admin_tightened_survive(self):
        body = _body(
            anonymizeUserId=True,
            anonymizeOrderId=True,
            anonymizeReferrer="exclude_query",
            forceCookielessTracking=True,
        )
        self.assertEqual("1", body["anonymizeUserId"])
        self.assertEqual("1", body["anonymizeOrderId"])
        self.assertEqual("exclude_query", body["anonymizeReferrer"])
        self.assertEqual("1", body["forceCookielessTracking"])

    def test_the_settings_an_admin_left_off_stay_off(self):
        body = _body()
        self.assertEqual("0", body["anonymizeUserId"])
        self.assertEqual("0", body["forceCookielessTracking"])

    def test_a_longer_mask_survives_and_a_shorter_one_grows(self):
        self.assertEqual("3", _body(ipAddressMaskLength=3)["ipAddressMaskLength"])
        self.assertEqual("2", _body(ipAddressMaskLength=1)["ipAddressMaskLength"])

    def test_the_password_goes_along_only_where_matomo_asks_for_it(self):
        self.assertEqual("", _body()["passwordConfirmation"])
        self.assertEqual(
            "secret", _body(randomizeConfigId=True)["passwordConfirmation"]
        )

    def test_only_a_gap_in_the_ip_settings_leads_to_a_write(self):
        self.assertFalse(_masked())
        self.assertTrue(_masked(useAnonymizedIpForVisitEnrichment=True))
        self.assertFalse(
            _masked(useAnonymizedIpForVisitEnrichment=True, ipAnonymizerEnabled=False)
        )
        self.assertFalse(
            _masked(useAnonymizedIpForVisitEnrichment=True, ipAddressMaskLength=1)
        )


if __name__ == "__main__":
    unittest.main()
