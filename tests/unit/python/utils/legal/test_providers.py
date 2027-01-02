# covers: tests/unit/python/utils/legal/_fixtures.py utils/legal/gateway.py utils/legal/providers.py utils/legal/schema.py
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import VOCABULARY, gitea, silent
from utils.legal.gateway import Sources, named, resolved
from utils.legal.providers import named_by_hand, require_processors
from utils.legal.schema import validate

KEY = "service_provider.legal.providers.svc-ai-demo"
OPENAI = {"name": "OpenAI", "country": "US", "safeguard": "adequacy"}


def _choosing() -> dict:
    declaration = gitea()
    declaration["processing"][1]["recipients"] = "instance"
    return declaration


def _instance(providers=None) -> dict:
    legal = {} if providers is None else {"providers": providers}
    return {"legal": legal}


def _state(roles: dict, instance: dict) -> tuple:
    applications = {app: {"services": {}} for app in roles}
    gateway = {"remote": False, "models": []}
    return roles, applications, Sources(instance, gateway, {}, VOCABULARY)


def _undeclared(roles: dict, instance: dict) -> list[str]:
    return named(*_state(roles, instance))[1]


class TestSchema(unittest.TestCase):
    def test_recipients_may_be_left_to_the_instance(self):
        self.assertEqual(validate(_choosing(), VOCABULARY, True), [])

    def test_any_other_word_is_no_recipient_list(self):
        declaration = gitea()
        declaration["processing"][1]["recipients"] = "operator"
        self.assertEqual(
            validate(declaration, VOCABULARY, True),
            [
                (
                    "processing[1].recipients: must be a list, `[]` when there is "
                    "nothing to declare"
                )
            ],
        )


class TestUndeclared(unittest.TestCase):
    def test_a_role_choosing_its_provider_needs_the_inventory_key(self):
        roles = {"svc-ai-demo": _choosing(), "web-app-quiet": silent()}
        self.assertEqual(_undeclared(roles, _instance()), [KEY])
        self.assertEqual(_undeclared(roles, _instance({"web-app-quiet": []})), [KEY])

    def test_an_empty_list_declares_that_no_provider_is_used(self):
        roles = {"svc-ai-demo": _choosing()}
        self.assertEqual(_undeclared(roles, _instance({"svc-ai-demo": []})), [])

    def test_a_role_with_fixed_recipients_needs_nothing(self):
        self.assertEqual(_undeclared({"web-app-gitea": gitea()}, _instance()), [])


class TestNamedByHand(unittest.TestCase):
    def test_an_empty_list_names_nobody(self):
        providers = {"svc-ai-demo": [], "web-app-chat": [OPENAI]}
        self.assertEqual(named_by_hand(_instance(providers)), {"web-app-chat"})
        self.assertEqual(named_by_hand(_instance()), set())

    def test_a_broken_entry_still_counts_so_that_its_check_sees_it(self):
        roles = {"svc-ai-demo": _choosing()}
        broken = _instance({"svc-ai-demo": None})
        self.assertEqual(named_by_hand(broken), {"svc-ai-demo"})
        with self.assertRaisesRegex(ValueError, f"{KEY}: must be a list"):
            resolved(*_state(roles, broken))


class TestResolved(unittest.TestCase):
    def test_the_declared_providers_replace_the_marker_only(self):
        roles = {"svc-ai-demo": _choosing()}
        filled = resolved(*_state(roles, _instance({"svc-ai-demo": [OPENAI]})))
        processing = filled["svc-ai-demo"]["processing"]
        self.assertEqual(processing[1]["recipients"], [OPENAI])
        self.assertEqual(processing[0]["recipients"], [])
        self.assertEqual(
            roles["svc-ai-demo"]["processing"][1]["recipients"], "instance"
        )

    def test_a_missing_declaration_names_the_key(self):
        with self.assertRaisesRegex(KeyError, KEY):
            resolved(*_state({"svc-ai-demo": _choosing()}, _instance()))

    def test_a_transfer_without_safeguard_is_refused(self):
        provider = {"name": "OpenAI", "country": "US"}
        with self.assertRaisesRegex(ValueError, f"{KEY}\\[0\\]: missing `safeguard`"):
            resolved(
                *_state(
                    {"svc-ai-demo": _choosing()},
                    _instance({"svc-ai-demo": [provider]}),
                )
            )


class TestProcessors(unittest.TestCase):
    def _instance(self, country):
        host = {"name": "Host", "purpose": "operation", "country": country}
        return {"legal": {"processors": [host]}}

    def test_a_valid_processor_passes(self):
        require_processors(self._instance("DE"), VOCABULARY)

    def test_a_transfer_without_safeguard_names_the_inventory_key(self):
        with self.assertRaisesRegex(
            ValueError, r"service_provider\.legal\.processors\[0\]: missing `safeguard`"
        ):
            require_processors(self._instance("US"), VOCABULARY)


if __name__ == "__main__":
    unittest.main()
