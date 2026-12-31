# covers: roles/web-app-discourse/meta/legal.yml roles/web-app-discourse/meta/services.yml
from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_LEGAL, ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "web-app-discourse"
UPSTREAM = {"automatically_download_gravatars": True}


class TestLegalRecipients(unittest.TestCase):
    def test_gravatar_is_a_recipient_exactly_while_discourse_asks_it(self) -> None:
        services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
        settings = {**UPSTREAM, **services["discourse"]["site_settings"]}
        named = {
            recipient["name"].partition(" ")[0]
            for entry in load_yaml_any(str(ROLE / ROLE_FILE_META_LEGAL))["processing"]
            if "contact" in entry["data"] and entry["recipients"] != "instance"
            for recipient in entry["recipients"]
        }
        self.assertEqual(
            "Gravatar" in named, settings["automatically_download_gravatars"]
        )


if __name__ == "__main__":
    unittest.main()
