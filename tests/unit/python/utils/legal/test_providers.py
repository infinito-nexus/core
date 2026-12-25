# covers: tests/unit/python/utils/legal/_fixtures.py utils/legal/providers.py utils/legal/schema.py
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import VOCABULARY, gitea, silent
from utils.legal.providers import merged, require_processors, undeclared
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
        self.assertEqual(undeclared(roles, _instance()), [KEY])
        self.assertEqual(undeclared(roles, _instance({"web-app-quiet": []})), [KEY])

    def test_an_empty_list_declares_that_no_provider_is_used(self):
        roles = {"svc-ai-demo": _choosing()}
        self.assertEqual(undeclared(roles, _instance({"svc-ai-demo": []})), [])

    def test_a_role_with_fixed_recipients_needs_nothing(self):
        self.assertEqual(undeclared({"web-app-gitea": gitea()}, _instance()), [])


class TestMerged(unittest.TestCase):
    def test_the_declared_providers_replace_the_marker_only(self):
        roles = {"svc-ai-demo": _choosing()}
        resolved = merged(roles, _instance({"svc-ai-demo": [OPENAI]}), VOCABULARY)
        processing = resolved["svc-ai-demo"]["processing"]
        self.assertEqual(processing[1]["recipients"], [OPENAI])
        self.assertEqual(processing[0]["recipients"], [])
        self.assertEqual(
            roles["svc-ai-demo"]["processing"][1]["recipients"], "instance"
        )

    def test_a_missing_declaration_names_the_key(self):
        with self.assertRaisesRegex(KeyError, KEY):
            merged({"svc-ai-demo": _choosing()}, _instance(), VOCABULARY)

    def test_a_transfer_without_safeguard_is_refused(self):
        provider = {"name": "OpenAI", "country": "US"}
        with self.assertRaisesRegex(ValueError, f"{KEY}\\[0\\]: missing `safeguard`"):
            merged(
                {"svc-ai-demo": _choosing()},
                _instance({"svc-ai-demo": [provider]}),
                VOCABULARY,
            )


class TestProcessors(unittest.TestCase):
    def _instance(self, country):
        host = {"name": "Host", "purpose": "operation", "country": country}
        return {"legal": {"processors": [host]}}

    def test_a_valid_processor_passes(self):
        self.assertIsNone(require_processors(self._instance("DE"), VOCABULARY))

    def test_a_transfer_without_safeguard_names_the_inventory_key(self):
        with self.assertRaisesRegex(
            ValueError, r"service_provider\.legal\.processors\[0\]: missing `safeguard`"
        ):
            require_processors(self._instance("US"), VOCABULARY)


if __name__ == "__main__":
    unittest.main()
