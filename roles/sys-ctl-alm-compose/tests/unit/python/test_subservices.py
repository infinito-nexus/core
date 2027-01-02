from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

VARS = PROJECT_ROOT / "roles/sys-ctl-alm-compose" / ROLE_FILE_VARS_MAIN
TELEGRAM = {"TELEGRAM_BOT_TOKEN": "1:x", "TELEGRAM_CHAT_ID": "42"}


class TestSubservices(unittest.TestCase):
    def ways(self, **variables: object) -> list[str]:
        expression = load_yaml(VARS)["SYSTEMCTL_ALARM_COMPOSER_SUBSERVICES"]
        templar = Templar(loader=DataLoader(), variables=variables)
        return templar.template(trust_as_template(expression))

    def test_the_direct_ways_stay_while_the_router_is_off(self) -> None:
        self.assertEqual(
            self.ways(SYS_CTL_ALM_ROUTER_ACTIVE=False), ["sys-ctl-alm-email"]
        )
        self.assertEqual(
            self.ways(SYS_CTL_ALM_ROUTER_ACTIVE=False, **TELEGRAM),
            ["sys-ctl-alm-email", "sys-ctl-alm-telegram"],
        )

    def test_the_router_is_the_one_way_while_it_is_on(self) -> None:
        self.assertEqual(
            self.ways(SYS_CTL_ALM_ROUTER_ACTIVE=True, **TELEGRAM),
            ["sys-ctl-alm-router"],
        )


if __name__ == "__main__":
    unittest.main()
