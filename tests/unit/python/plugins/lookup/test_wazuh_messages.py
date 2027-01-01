# covers: plugins/lookup/wazuh_messages.py utils/roles/applications/wazuh/** roles/web-app-wazuh/meta/services.yml roles/web-app-prometheus/meta/services.yml roles/web-app-wazuh/locale/**
from __future__ import annotations

import json
import unittest
import unittest.mock

from ansible.errors import AnsibleError

from plugins.lookup.wazuh_messages import ALERTMANAGER, LookupModule
from utils.cache import ROLES_DIR
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ADDRESS = "192.168.56.254:9093"
SERVER = {
    "host": "mail.test",
    "port": 25,
    "from": "wazuh@mail.test",
    "domain": "mail.test",
    "external": True,
    "tls": False,
    "start_tls": False,
}
PERSON = {"email": "person@mail.test"}


def declared(role: str, *path: str) -> object:
    found = load_yaml_any(str(ROLES_DIR / role / ROLE_FILE_META_SERVICES))
    for key in path:
        found = found[key]
    return found


class TestWhoIsTold(unittest.TestCase):
    def look(
        self,
        address: str = "",
        *,
        mail: object = False,
        person: dict | None = None,
        **changes: object,
    ) -> dict:
        """
        Args:
            address: where the Alertmanager is.
            mail: what the inventory says about the mail server.
            person: the administrator of the inventory.
            changes: settings of the messages that differ from the role.
        """
        settings = {**declared(WATCHER, "manager", "messages"), **changes}
        languages = declared(ALERTMANAGER, "alertmanager", "messages", "languages")
        answers = {
            "config": lambda terms, variables: [
                {
                    WATCHER: settings,
                    ALERTMANAGER: dict.fromkeys(languages, "de"),
                }[terms[0]]
            ],
            "email": lambda terms, variables: [{**SERVER, "enabled": mail}],
            "users": lambda terms, variables: [person or PERSON],
            "tls": lambda terms, variables: ["https://wazuh.test/"],
        }
        lookup = LookupModule()
        lookup._loader = lookup._templar = unittest.mock.MagicMock()
        groups = {WATCHER: ["a"], "web-app-gone": []}
        with unittest.mock.patch(
            "plugins.lookup.wazuh_messages.lookup_loader"
        ) as found:
            found.get.side_effect = lambda name, **_: unittest.mock.MagicMock(
                run=answers[name]
            )
            return lookup.run([], variables={"groups": groups}, alertmanager=address)[0]

    def recipients(self, plan: dict) -> list[str]:
        return [
            one["recipient"]
            for channel in plan["channels"].values()
            for one in channel.get("email", {}).get("recipient_list", [])
        ]

    def test_the_alertmanager_is_told_in_the_languages_of_its_receivers(self) -> None:
        plan = self.look(ADDRESS, mail="true")
        (channel,) = plan["channels"].values()
        self.assertIn(ADDRESS, channel["webhook"]["url"])
        self.assertIn("what_de", json.dumps(plan["findings"]["actions"]))
        self.assertTrue(plan["denied"])

    def test_without_one_the_administrator_gets_a_mail(self) -> None:
        self.assertEqual([PERSON["email"]], self.recipients(self.look(mail="true")))
        reached = {**PERSON, "secondary_email": "private@mail.test"}
        plan = self.look(mail=True, person=reached)
        self.assertEqual([reached["secondary_email"]], self.recipients(plan))

    def test_without_a_mail_server_nobody_is_told(self) -> None:
        for off in (False, "false"):
            plan = self.look(mail=off)
            self.assertEqual({}, plan["channels"])
            self.assertIsNone(plan["findings"])

    def test_an_exception_without_an_owner_stops_the_deploy(self) -> None:
        given = {"rule": "container/shell", "application": "a", "reason": "b"}
        with self.assertRaisesRegex(AnsibleError, "owner"):
            self.look(mail=True, exceptions=[{**given, "until": "2027-01-01"}])


if __name__ == "__main__":
    unittest.main()
