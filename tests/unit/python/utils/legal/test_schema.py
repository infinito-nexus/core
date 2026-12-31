# covers: tests/unit/python/utils/legal/_fixtures.py utils/legal/schema.py
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import VOCABULARY, gitea, silent
from utils.legal.schema import processors_problems, validate


def _web(declaration):
    return validate(declaration, VOCABULARY, True)


def _plain(declaration):
    return validate(declaration, VOCABULARY, False)


class TestValidDeclarations(unittest.TestCase):
    def test_full_web_declaration_passes(self):
        self.assertEqual(_web(gitea()), [])

    def test_explicit_empty_lists_pass(self):
        self.assertEqual(_plain(silent()), [])

    def test_route_none_with_reason_passes(self):
        declaration = gitea()
        declaration["native_entry"] = {"route": "none", "reason": "no menu"}
        self.assertEqual(_web(declaration), [])


class TestStructure(unittest.TestCase):
    def test_unknown_top_key_fails(self):
        declaration = silent()
        declaration["cookies"] = []
        self.assertEqual(_plain(declaration), ["legal: unknown key `cookies`"])

    def test_missing_top_key_fails(self):
        declaration = silent()
        del declaration["storage"]
        self.assertEqual(_plain(declaration), ["legal: missing `storage`"])

    def test_null_list_fails_instead_of_meaning_empty(self):
        declaration = silent()
        declaration["processing"] = None
        self.assertEqual(
            _plain(declaration),
            ["processing: must be a list, `[]` when there is nothing to declare"],
        )

    def test_declaration_must_be_a_mapping(self):
        self.assertEqual(_web(None), ["legal: must be a mapping"])

    def test_missing_field_in_entry_names_it(self):
        declaration = gitea()
        del declaration["processing"][0]["evidence"]
        self.assertEqual(_web(declaration), ["processing[0]: missing `evidence`"])

    def test_unknown_field_in_entry_fails(self):
        declaration = gitea()
        declaration["storage"][0]["domain"] = "example.org"
        self.assertEqual(_web(declaration), ["storage[0]: unknown key `domain`"])


class TestVocabularies(unittest.TestCase):
    def test_unknown_purpose_fails(self):
        declaration = gitea()
        declaration["processing"][0]["purpose"] = "marketing"
        self.assertEqual(
            _web(declaration),
            [
                (
                    "processing[0].purpose: `marketing` is not a key of the "
                    "`purposes` vocabulary"
                )
            ],
        )

    def test_unknown_cookie_category_fails(self):
        declaration = gitea()
        declaration["storage"][0]["category"] = "tracking"
        self.assertEqual(
            _web(declaration),
            [
                (
                    "storage[0].category: `tracking` is not a key of the "
                    "`cookie_categories` vocabulary"
                )
            ],
        )

    def test_empty_data_list_fails(self):
        declaration = gitea()
        declaration["processing"][0]["data"] = []
        self.assertEqual(
            _web(declaration), ["processing[0].data: must be a non-empty list"]
        )


class TestTransfers(unittest.TestCase):
    def test_transfer_outside_eea_needs_safeguard(self):
        declaration = gitea()
        del declaration["external_hosts"][0]["safeguard"]
        self.assertEqual(
            _web(declaration),
            ["external_hosts[0]: missing `safeguard` for the transfer to US"],
        )

    def test_eea_country_takes_no_safeguard(self):
        declaration = gitea()
        declaration["processing"][1]["recipients"][0]["country"] = "NO"
        self.assertEqual(
            _web(declaration),
            [
                (
                    "processing[1].recipients[0].safeguard: only a country outside "
                    "the EU and EEA takes one"
                )
            ],
        )

    def test_country_must_be_alpha_2(self):
        declaration = gitea()
        declaration["external_hosts"][0]["country"] = "USA"
        self.assertEqual(
            _web(declaration),
            ["external_hosts[0].country: `USA` is no ISO 3166-1 alpha-2 code"],
        )


class TestAi(unittest.TestCase):
    def test_interaction_needs_a_model_location(self):
        declaration = gitea()
        declaration["ai"]["interaction"] = True
        self.assertEqual(
            _web(declaration),
            [
                (
                    "ai.models: `none` exactly when neither `interaction` nor "
                    "`synthetic` holds"
                )
            ],
        )

    def test_flag_must_be_bool(self):
        declaration = gitea()
        declaration["ai"]["synthetic"] = "no"
        self.assertEqual(_web(declaration), ["ai.synthetic: must be true or false"])

    def test_a_service_belongs_to_a_role_with_ai(self):
        declaration = gitea()
        declaration["ai"]["service"] = "litellm"
        self.assertEqual(len(_web(declaration)), 1)
        declaration["ai"].update(interaction=True, models="provider")
        self.assertEqual(_web(declaration), [])


class TestProcessors(unittest.TestCase):
    def _problems(self, **changes):
        host = {"name": "Host", "purpose": "operation", "country": "DE", **changes}
        return processors_problems("processors", [host], VOCABULARY)

    def test_a_processor_in_the_eea_passes(self):
        self.assertEqual(self._problems(), [])

    def test_a_transfer_without_safeguard_and_a_country_name_are_refused(self):
        self.assertEqual(
            self._problems(country="US"),
            ["processors[0]: missing `safeguard` for the transfer to US"],
        )
        self.assertEqual(
            self._problems(country="Germany"),
            ["processors[0].country: `Germany` is no ISO 3166-1 alpha-2 code"],
        )
        self.assertEqual(self._problems(country="US", safeguard="adequacy"), [])


class TestNativeEntry(unittest.TestCase):
    def test_web_face_without_route_fails(self):
        declaration = gitea()
        del declaration["native_entry"]
        self.assertEqual(
            _web(declaration),
            ["native_entry: a role with a web face must declare its route"],
        )

    def test_route_without_web_face_fails(self):
        self.assertEqual(
            _plain(gitea()),
            ["native_entry: only a role with a web face declares a route"],
        )

    def test_script_without_reason_fails(self):
        declaration = gitea()
        declaration["native_entry"] = {"route": "script"}
        self.assertEqual(
            _web(declaration),
            [
                (
                    "native_entry.reason: route `script` must say why the earlier "
                    "routes do not fit"
                )
            ],
        )

    def test_selector_route_needs_selector(self):
        declaration = gitea()
        declaration["native_entry"] = {"route": "selector"}
        self.assertEqual(
            _web(declaration),
            ["native_entry.selector: required by and only by route `selector`"],
        )

    def test_unknown_route_fails(self):
        declaration = gitea()
        declaration["native_entry"] = {"route": "iframe"}
        self.assertEqual(
            _web(declaration),
            ["native_entry.route: `iframe` is not a key of the `routes` vocabulary"],
        )

    def test_page_must_be_an_absolute_path(self):
        for page, expected in (
            ("/deployed/", []),
            ("deployed", ["native_entry.page: `deployed` is no absolute URL path"]),
            (7, ["native_entry.page: `7` is no absolute URL path"]),
        ):
            with self.subTest(page=page):
                declaration = gitea()
                declaration["native_entry"]["page"] = page
                self.assertEqual(_web(declaration), expected)

    def test_only_an_application_setting_may_differ_per_network(self):
        expected = [
            "native_entry.per_network: only `true`, and only with route `setting`"
        ]
        for route, value, problems in (
            ("setting", True, []),
            ("setting", False, expected),
            ("selector", True, expected),
        ):
            with self.subTest(route=route, value=value):
                declaration = gitea()
                native = declaration["native_entry"]
                if route == "setting":
                    del native["selector"]
                native.update(route=route, per_network=value)
                self.assertEqual(_web(declaration), problems)

    def test_redirect_with_paths_passes(self):
        declaration = gitea()
        declaration["native_entry"] = {
            "route": "redirect",
            "paths": {"imprint": "/imprint.html", "privacy": "/about/privacy"},
        }
        self.assertEqual(_web(declaration), [])

    def test_redirect_needs_paths_and_only_redirect_takes_them(self):
        missing = gitea()
        missing["native_entry"] = {"route": "redirect"}
        stray = gitea()
        stray["native_entry"] = {"route": "setting", "paths": {"imprint": "/i"}}
        expected = ["native_entry.paths: required by and only by route `redirect`"]
        self.assertEqual(_web(missing), expected)
        self.assertEqual(_web(stray), expected)

    def test_redirect_paths_reject_unknown_page_relative_path_and_duplicates(self):
        declaration = gitea()
        declaration["native_entry"] = {
            "route": "redirect",
            "paths": {"faq": "/faq", "imprint": "legal;", "privacy": "/faq"},
        }
        self.assertEqual(
            _web(declaration),
            [
                (
                    "native_entry.paths: `faq` is none of ['imprint', 'privacy', "
                    "'cookies', 'ai', 'licences', 'accessibility', 'terms']"
                ),
                "native_entry.paths.imprint: `legal;` is no absolute URL path",
                "native_entry.paths: every address may lead to one page only",
            ],
        )

    def test_redirect_paths_must_not_be_empty(self):
        declaration = gitea()
        declaration["native_entry"] = {"route": "redirect", "paths": {}}
        self.assertEqual(
            _web(declaration),
            ["native_entry.paths: must map a legal page to the application's address"],
        )

    def test_redirect_needs_a_page_that_every_site_has(self):
        declaration = gitea()
        declaration["native_entry"] = {"route": "redirect", "paths": {"terms": "/tos"}}
        self.assertEqual(
            _web(declaration),
            [
                (
                    "native_entry.paths: must map at least one of "
                    "['imprint', 'privacy', 'cookies']"
                )
            ],
        )


if __name__ == "__main__":
    unittest.main()
