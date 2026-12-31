from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.agents import STATE
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.applications.wazuh.rulebook import (
    engine_errors,
    owasp_errors,
    power_errors,
    ruleset_errors,
)
from utils.roles.applications.wazuh.texts import text_errors
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import ROLES_DIR

AGENT = STATE[0]


def _declared(role: str) -> dict:
    return load_yaml_any(str(ROLES_DIR / role / ROLE_FILE_META_SERVICES))


class TestTheRulebookOfWazuh(unittest.TestCase):
    def assert_none(self, errors: list[str], fix: str) -> None:
        if errors:
            self.fail("\n  " + "\n  ".join(errors) + f"\n\n{fix}")

    def test_every_rule_names_its_application_and_has_a_page(self) -> None:
        content = _declared(WATCHER)["manager"]["content"]
        self.assert_none(
            ruleset_errors(ROLES_DIR, content["limits"], content["shares"]),
            f"roles/{WATCHER}/README.md describes what files/wazuh/ of a role holds.",
        )

    def test_every_urgent_rule_has_a_text_for_its_message(self) -> None:
        self.assert_none(
            text_errors(ROLES_DIR),
            f"roles/{WATCHER}/README.md describes the texts of a message.",
        )

    def test_the_content_works_with_every_container_engine(self) -> None:
        self.assert_none(
            engine_errors(ROLES_DIR),
            "Read the application, its event and its image instead: the agent "
            "writes them for every container engine.",
        )

    def test_every_category_of_the_owasp_top_10_is_seen_or_has_a_reason(self) -> None:
        self.assert_none(
            owasp_errors(ROLES_DIR),
            f"Complete roles/{WATCHER}/files/wazuh/owasp.yml.",
        )

    def test_the_rights_of_the_containers_are_the_declared_ones(self) -> None:
        self.assert_none(
            power_errors(
                ROLES_DIR, _declared(AGENT)["svc-wazuh-agent"]["watch"]["powers"]
            ),
            f"Bring watch.powers in roles/{AGENT}/{ROLE_FILE_META_SERVICES} in line "
            "with the role, or take the right away from its container.",
        )


if __name__ == "__main__":
    unittest.main()
