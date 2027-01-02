# covers: plugins/lookup/wazuh_ruleset.py utils/roles/applications/wazuh/** roles/web-app-wazuh/files/wazuh/**
from __future__ import annotations

import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

from ansible.errors import AnsibleError

from plugins.lookup.wazuh_ruleset import LookupModule
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

HOSTS = {"web-app-chat": ["a"], "web-app-shop": ["b"], "web-app-gone": []}
SCANNER, SOCKET = "sys-ctl-hlth-scanner", ["container-socket"]
SETTINGS = {
    ("sys-svc-wazuh-agent", "services.svc-wazuh-agent"): {
        "relay": {"profile": "events"},
        "watch": {"powers": {SCANNER: SOCKET, "web-app-chat": ["privileged"]}},
    },
    ("web-app-wazuh", "services.manager.content.pages"): "https://pages",
    (SCANNER, "services"): {"scanner": {"image": "example.org/scanner"}},
}


class TestWazuhRuleset(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles = Path(tmp.name)
        self.flavor = ""
        for role in HOSTS:
            compose = self.roles / role / ROLE_FILE_TEMPL_COMPOSE
            compose.parent.mkdir(parents=True)
            compose.write_text("services: {}")

    def look(
        self, scope: str | None, reachable: bool = False, **contracts: object
    ) -> list[dict]:
        """
        Args:
            scope: the scope the lookup is asked for.
            reachable: whether it is asked how to reach each application.
            contracts: the ``monitoring`` of each entity, the overrides of the
                inventory included.
        """
        others = {
            "container": lambda terms, variables: [f"/opt/{terms[0]}"],
            "tls": lambda terms, variables: [f"https://{terms[0]}.example"],
            "unit_name": lambda terms, variables: [f"{terms[0]}.1.0.example.service"],
        }

        def config(terms, variables):
            role, path, *default = terms
            if (role, path) in SETTINGS:
                return [SETTINGS[role, path]]
            entity = role.removeprefix("web-app-")
            if path == f"services.{entity}.flavor":
                return [self.flavor]
            self.assertEqual(f"services.{entity}.monitoring", path)
            return [contracts.get(entity, default[0])]

        lookup = LookupModule()
        lookup._loader = lookup._templar = unittest.mock.MagicMock()
        module = "plugins.lookup.wazuh_ruleset"
        with (
            unittest.mock.patch(f"{module}.ROLES_DIR", self.roles),
            unittest.mock.patch(f"{module}.lookup_loader") as loader,
        ):
            loader.get.side_effect = lambda name, **_: unittest.mock.MagicMock(
                run=others.get(name, config)
            )
            variables = {"groups": HOSTS, "group_names": ["web-app-shop"]}
            found = lookup.run(
                [], variables=variables, scope=scope, reachable=reachable
            )
            self.found = found[0]
            return self.found["applications"]

    def test_the_images_the_platform_starts_for_itself_have_their_rights(self) -> None:
        self.look("host")
        self.assertEqual(
            {"example.org/scanner": ["container-socket"]}, self.found["images"]
        )

    def test_the_content_of_the_deployed_roles_comes_along(self) -> None:
        shared = "title: shared\ncategory: applications\ndescription: all\n"
        for role, name, text in (
            ("web-app-wazuh", "integration.yml", shared),
            ("web-app-chat", "rules/one.yml", "metadata: {title: One}\n"),
            ("web-app-chat", "runbooks/one.md", "# One\n"),
            ("web-app-gone", "rules/two.yml", "metadata: {title: Two}\n"),
        ):
            path = self.roles / role / "files/wazuh" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.look("deployment")
        (integration,) = self.found["integrations"]
        (rule,) = integration["rules"]
        self.assertEqual("One", rule["metadata"]["title"])
        self.assertRegex(rule["metadata"]["documentation"], "^https://pages/.*/one.md$")

    def names(self, scope: str) -> list[str]:
        return [found["application"] for found in self.look(scope)]

    def test_the_deployment_holds_every_role_with_a_host(self) -> None:
        self.assertEqual(["web-app-chat", "web-app-shop"], self.names("deployment"))

    def test_a_host_holds_its_own_roles(self) -> None:
        self.assertEqual(["web-app-shop"], self.names("host"))

    def test_the_inventory_overrides_the_profile_of_one_application(self) -> None:
        self.assertEqual(
            {"web-app-chat": "full", "web-app-shop": "events"},
            {
                found["application"]: found["profile"]
                for found in self.look("deployment", chat={"profile": "full"})
            },
        )

    def test_only_an_application_behind_the_proxy_is_reached_by_its_address(
        self,
    ) -> None:
        found = self.look("deployment", reachable=True, chat={"log": "proxy"})
        self.assertEqual(
            {
                "web-app-chat": ("/opt/web-app-chat", "https://web-app-chat.example"),
                "web-app-shop": ("/opt/web-app-shop", ""),
            },
            {
                entry["application"]: (entry["instance"], entry["url"])
                for entry in found
            },
        )
        self.assertNotIn("url", self.look("deployment")[0])

    def test_a_unit_carries_the_name_the_deploy_gives_it(self) -> None:
        self.flavor = "kernel"
        found = self.look(
            "deployment",
            chat={"log": "unit:web-app-chat"},
            shop={"log": {"kernel": "unit:shopd.service", "user": "unit:shop.scope"}},
        )
        self.assertEqual(
            ["web-app-chat.1.0.example.service", "shopd.service"],
            [entry["unit"] for entry in found],
        )

    def test_a_scope_nobody_knows_and_a_wrong_contract_are_refused(self) -> None:
        with self.assertRaisesRegex(AnsibleError, "scope must be"):
            self.look(None)
        with self.assertRaisesRegex(AnsibleError, "web-app-chat: monitoring.profile"):
            self.look("deployment", chat={"profile": "some"})


if __name__ == "__main__":
    unittest.main()
