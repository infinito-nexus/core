from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.converge import values
from utils.roles.applications.forms import is_lock_pending, locks
from utils.roles.mapping import ROLE_FILE_META_FORMS, ROLE_FILE_META_SERVICES

APPLICATION = "web-app-stalwart"
ROLE = PROJECT_ROOT / "roles" / APPLICATION
FORMS = ROLE / ROLE_FILE_META_FORMS
SERVICES = ROLE / ROLE_FILE_META_SERVICES
SECONDS = 60
BAN_FIELDS = ("authBanPeriod", "abuseBanPeriod", "loiterBanPeriod", "scanBanPeriod")


def _forms() -> dict:
    return load_yaml_any(str(FORMS), default_if_missing={})


def _services() -> dict:
    return DataLoader().load_from_file(str(SERVICES), trusted_as_template=True)


def _application(period_ms: int) -> dict:
    stalwart = _services()["stalwart"]
    return {
        "services": {
            "stalwart": {
                "bans": {"period_ms": period_ms},
                "client_ip": dict(stalwart["client_ip"]),
            }
        }
    }


class TestSecurityForms(unittest.TestCase):
    def test_the_forms_carry_the_settings_the_converge_wrote_before(self) -> None:
        application = _application(SECONDS * 1000)
        self.assertEqual(
            dict.fromkeys(BAN_FIELDS, SECONDS * 1000),
            values("security", _forms(), application, {}),
        )
        self.assertEqual(
            {"clientIpSource": "forwarded", "forwardedHops": 1},
            values("http", _forms(), application, {}),
        )

    def test_no_lock_reaches_the_webui_yet_and_an_issue_tracks_it(self) -> None:
        forms = _forms()
        for form in ("security", "http"):
            with self.subTest(form=form):
                self.assertTrue(is_lock_pending(forms[form]))
        self.assertEqual(
            [], locks(APPLICATION, forms, _application(SECONDS * 1000), {}, {})
        )


if __name__ == "__main__":
    unittest.main()
