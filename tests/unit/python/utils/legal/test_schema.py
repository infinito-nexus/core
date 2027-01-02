# covers: tests/unit/python/utils/legal/_fixtures.py utils/legal/schema.py
from __future__ import annotations

import unittest

from tests.unit.python.utils.legal._fixtures import VOCABULARY, gitea, silent
from utils.legal.schema import (
    processors_problems,
    recipients_problems,
    upstream_problems,
    validate,
)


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


class TestCleared(unittest.TestCase):
    def _refused(self, **facts: str) -> bool:
        declaration = gitea()
        declaration["storage"][0].update(facts)
        problems = _web(declaration)
        self.assertTrue(all(p.startswith("storage[0].cleared:") for p in problems))
        return bool(problems)

    def test_an_entry_that_outlives_the_browser_names_what_ends_it_with_the_session(
        self,
    ):
        for kind in ("local_storage", "indexed_db", "cache"):
            with self.subTest(kind=kind):
                self.assertTrue(self._refused(kind=kind, lifetime="session"))
                self.assertTrue(
                    self._refused(kind=kind, lifetime="session", cleared=" ")
                )
                self.assertFalse(
                    self._refused(kind=kind, lifetime="session", cleared="auth.js")
                )
                self.assertFalse(self._refused(kind=kind, lifetime="deletion"))

    def test_an_entry_the_browser_or_the_visitor_ends_names_no_such_place(self):
        for facts in (
            {"kind": "cookie", "lifetime": "session"},
            {"kind": "session_storage", "lifetime": "session"},
            {"kind": "local_storage", "lifetime": "deletion"},
        ):
            with self.subTest(facts=facts):
                self.assertFalse(self._refused(**facts))
                self.assertTrue(self._refused(**facts, cleared="auth.js"))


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


PINNED = "ai.pinned: only `true`, and only beside `service`"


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

    def test_the_ai_may_run_through_several_services(self):
        declaration = gitea()
        declaration["ai"].update(interaction=True, models="provider")
        for service, problems in ((["litellm", "webui"], 0), ([], 1), (["", 3], 1)):
            with self.subTest(service=service):
                declaration["ai"]["service"] = service
                self.assertEqual(len(_web(declaration)), problems)

    def test_a_direct_way_is_a_path_beside_a_service(self):
        for facts, problems in (
            ({"service": "litellm", "direct": "chat.bridge"}, 0),
            ({"direct": "chat.bridge"}, 1),
            ({"service": "litellm", "direct": "bridge"}, 1),
            ({"service": "litellm", "direct": "https://api.acme.example"}, 1),
            ({"service": "litellm", "direct": ["chat.bridge"]}, 1),
        ):
            with self.subTest(facts=facts):
                declaration = gitea()
                declaration["ai"].update(interaction=True, models="provider", **facts)
                found = _web(declaration)
                self.assertEqual(len(found), problems, found)
                self.assertTrue(all(p.startswith("ai.direct: ") for p in found))

    def test_a_retention_may_name_the_setting_that_holds_its_days(self):
        for value, problems in (
            ({"days": "statistics.kept.days"}, 0),
            ({"days": 180}, 1),
            ({"days": "statistics"}, 1),
            ({"days": "https://api.acme.example"}, 1),
            ({"days": "statistics.kept", "months": 6}, 1),
            ({}, 1),
        ):
            with self.subTest(value=value):
                declaration = gitea()
                declaration["processing"][0]["retention"] = value
                found = _web(declaration)
                self.assertEqual(len(found), problems, found)
                self.assertTrue(
                    all(p.startswith("processing[0].retention: ") for p in found)
                )

    def test_a_pin_is_true_beside_a_service(self):
        for facts, problems in (
            ({"service": "litellm", "pinned": True}, []),
            ({"service": "litellm", "pinned": False}, [PINNED]),
            ({"service": "litellm", "pinned": "chat"}, [PINNED]),
            ({"pinned": True}, [PINNED]),
        ):
            with self.subTest(facts=facts):
                declaration = gitea()
                declaration["ai"].update(interaction=True, models="provider", **facts)
                self.assertEqual(_web(declaration), problems)


class TestOnward(unittest.TestCase):
    def test_the_second_transfer_needs_a_country_outside_the_eea_and_a_safeguard(self):
        us = {"country": "US", "safeguard": "standard_clauses"}
        for onward, problem in (
            (us, None),
            ({"country": "US"}, "onward: missing `safeguard`"),
            ({"safeguard": "standard_clauses"}, "onward: missing `country`"),
            ({**us, "country": "DE"}, "onward.country: must lie outside"),
            ({**us, "country": "USA"}, "onward.country: `USA` is no ISO"),
            ({**us, "safeguard": "trust"}, "onward.safeguard: `trust`"),
            ({**us, "name": "Acme Inc."}, "onward: unknown key `name`"),
            ("US", "onward: must be a mapping"),
        ):
            company = {"name": "Acme Ltd.", "country": "FR", "onward": onward}
            entry = {**company, "host": "api.acme.example", "evidence": "Terms, 4.1"}
            for where, found in (
                ("list[0]", recipients_problems("list", [company], VOCABULARY)),
                ("acme", upstream_problems("acme", entry, VOCABULARY)),
            ):
                with self.subTest(onward=onward, where=where):
                    self.assertEqual(len(found), 1 if problem else 0, found)
                    self.assertTrue(
                        all(line.startswith(f"{where}.{problem}") for line in found),
                        found,
                    )


class TestUpstream(unittest.TestCase):
    def _problems(self, **changes):
        entry = {
            "name": "Acme Inc.",
            "country": "US",
            "safeguard": "adequacy",
            "host": "api.acme.example",
            "evidence": "https://acme.example/privacy",
            **changes,
        }
        return upstream_problems("acme", entry, VOCABULARY)

    def test_a_recipient_with_host_and_evidence_passes(self):
        self.assertEqual(self._problems(), [])

    def test_a_role_stands_alone(self):
        pool = {"role": "svc-ai-pool"}
        self.assertEqual(upstream_problems("pool", pool, VOCABULARY), [])
        self.assertEqual(
            upstream_problems("pool", {"role": ""}, VOCABULARY),
            ["pool.role: must be a non-empty string"],
        )
        self.assertIn("acme: unknown key `name`", self._problems(role="svc-ai-pool"))

    def test_every_broken_field_is_named(self):
        for changes, key in (
            ({"name": ""}, "acme.name"),
            ({"host": "https://api.acme.example/v1"}, "acme.host"),
            ({"country": "Germany"}, "acme.country"),
            ({"evidence": ""}, "acme.evidence"),
        ):
            with self.subTest(key=key):
                problems = self._problems(**changes)
                self.assertEqual([problem.split(":")[0] for problem in problems], [key])

    def test_a_missing_field_is_named(self):
        self.assertIn(
            "host", str(upstream_problems("acme", {"name": "Acme"}, VOCABULARY))
        )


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

    def test_per_network_names_only_what_differs_from_the_route(self):
        expected = [
            (
                "native_entry.per_network: only `true` with route `setting` or `false` "
                "with route `selector`"
            )
        ]
        for route, value, problems in (
            ("setting", True, []),
            ("setting", False, expected),
            ("setting", 1, expected),
            ("selector", False, []),
            ("selector", 0, expected),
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
