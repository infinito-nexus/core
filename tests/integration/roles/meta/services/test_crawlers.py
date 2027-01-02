"""Every role that declares ``crawlers`` declares it completely.

``utils/roles/applications/services/crawlers.py`` refuses a block with a gap
when a deploy renders the vhost. Here the same reader sees the block of every
role before a deploy does, with the switches of both parts on.

The check page sets cookies on the site of the application, so the role names
them in ``meta/legal.yml``, from which the cookie page of the site is built.
"""

from __future__ import annotations

import copy
import unittest
from fnmatch import fnmatchcase

from utils.cache.applications import get_application_defaults
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.config import get
from utils.roles.applications.services.crawlers import (
    crawlers_path,
    get_crawlers_config,
)
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_LEGAL

from . import PROJECT_ROOT

COOKIES = ("cookie-verification-0", "auth-0")


class TestCrawlers(unittest.TestCase):
    def setUp(self) -> None:
        self.applications = copy.deepcopy(
            dict(get_application_defaults(roles_dir=PROJECT_ROOT / "roles"))
        )
        self.blocks = {
            application_id: block
            for application_id in filter(entity_name, self.applications)
            if (
                block := get(
                    applications=self.applications,
                    application_id=application_id,
                    config_path=crawlers_path(application_id),
                    strict=False,
                    default={},
                )
            )
            and "ways" in block
        }

    def test_a_role_declares_the_block(self) -> None:
        self.assertTrue(self.blocks)

    def test_the_proxy_can_read_every_block(self) -> None:
        for application_id, block in self.blocks.items():
            with self.subTest(application_id):
                block["limit"]["enabled"] = block["check"]["enabled"] = True
                config = get_crawlers_config(self.applications, application_id)
                self.assertTrue(config["active"])

    def test_every_role_names_the_cookies_of_the_check_page(self) -> None:
        for application_id, block in self.blocks.items():
            block["limit"]["enabled"] = block["check"]["enabled"] = True
            config = get_crawlers_config(self.applications, application_id)
            legal = load_yaml_any(
                PROJECT_ROOT / "roles" / application_id / ROLE_FILE_META_LEGAL
            )
            declared = [entry["name"] for entry in legal["storage"]]
            for cookie in COOKIES:
                name = f"{config['check']['cookie']}-{cookie}"
                with self.subTest(application_id, cookie=name):
                    self.assertTrue(
                        any(fnmatchcase(name, pattern) for pattern in declared),
                        f"{ROLE_FILE_META_LEGAL} names no cookie like {name}",
                    )


if __name__ == "__main__":
    unittest.main()
