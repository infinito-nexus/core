# covers: tests/unit/python/utils/legal/_fixtures.py utils/legal/** roles/web-svc-legal/files/**
from __future__ import annotations

import unittest
from dataclasses import replace
from typing import Any

from tests.unit.python.utils.legal._fixtures import VOCABULARY, silent
from utils.legal.gateway import (
    GATEWAY_ROLE,
    Sources,
    lists_in_doubt,
    named,
    reached,
    resolved,
)

APP = "web-app-chat"
KEY = f"service_provider.legal.providers.{APP}"
GATEWAY_KEY = "service_provider.legal.providers.svc-ai-litellm"
ACME = {"name": "Acme Inc.", "country": "US", "safeguard": "standard_clauses"}
NORD = {"name": "Nord AS", "country": "NO"}
HAND = {"name": "Chosen by hand", "country": "DE"}
UPSTREAMS: dict[str, dict[str, Any]] = {
    "acme": {**ACME, "host": "api.acme.example", "evidence": "https://acme.example"},
    "nord": {**NORD, "host": "api.nord.example", "evidence": "https://nord.example"},
    "pool": {"role": "svc-ai-pool"},
}
DIRECT = "https://api.acme.example/v1/chat"
ELSEWHERE = {"api_base": "https://eu.api.acme.example/v1"}
_BROKER_ON = {"broker": {"enabled": True, "shared": True}}


def _model(provider: str, **facts: Any) -> dict[str, Any]:
    return {"alias": f"{provider}/large", "provider": provider, **facts}


def _role(models: str) -> dict[str, Any]:
    return {
        **silent(),
        "processing": [
            {"purpose": "ai", "recipients": "instance"},
            {"purpose": "content", "recipients": []},
        ],
        "ai": {"interaction": True, "synthetic": True, "models": models},
    }


def _state(
    declared: str, litellm: Any, by_hand: Any, remote: bool, models: Any
) -> tuple[Any, ...]:
    return (
        {APP: _role(declared)},
        {APP: {"services": {"litellm": {"enabled": litellm}}}},
        Sources(
            {"legal": {"providers": by_hand or {}}},
            {"remote": remote, "models": list(models)},
            UPSTREAMS,
            VOCABULARY,
        ),
    )


def _named(
    *models: dict[str, Any], by_hand: Any = None, remote: bool = False
) -> tuple[dict[str, Any], list[str]]:
    roles, missing = named(*_state("instance", True, by_hand, remote, models))
    return roles[APP], missing


def _alone(declared: str, litellm: Any, *models: Any) -> tuple[dict, list[str]]:
    roles, missing = named(*_state(declared, litellm, None, False, models))
    return roles[APP], missing


def _recipients(role: dict[str, Any]) -> Any:
    return role["processing"][0]["recipients"]


class TestPinned(unittest.TestCase):
    def _found(self, chat_model: str, by_hand: Any = None, remote: bool = False) -> Any:
        models = [_model("acme"), _model("nord")]
        roles, applications, sources = _state("provider", True, by_hand, remote, models)
        roles[APP]["ai"].update(service="litellm", pinned=True)
        sources.gateway["chat_model"] = chat_model
        roles, missing = named(roles, applications, sources)
        return _recipients(roles[APP]), missing, roles[APP]["ai"]["models"]

    def test_only_the_provider_behind_the_chat_model_is_named(self):
        self.assertEqual(self._found("nord/large"), ([NORD], [], "provider"))

    def test_a_local_chat_model_names_nobody(self):
        self.assertEqual(self._found("small:1b"), ([], [], "instance"))

    def test_the_gateway_of_another_host_names_its_whole_list(self):
        found = self._found("small:1b", {"svc-ai-litellm": [HAND]}, remote=True)
        self.assertEqual(found, ([HAND], [], "provider"))
        self.assertEqual(self._found("small:1b", remote=True)[1], [GATEWAY_KEY])


class TestReached(unittest.TestCase):
    def _found(
        self, chat_model: str, *beside: str, by_hand: Any = None
    ) -> dict[str, Any]:
        wiki = "web-app-wiki"
        chat = _role("provider")
        chat["ai"].update(service="litellm", pinned=True)
        roles = {APP: chat, wiki: _role("provider"), GATEWAY_ROLE: _role("provider")}
        on = {"litellm": {"enabled": True, "shared": True}}
        applications = {app: {"services": on} for app in roles}
        sources = _state(
            "provider", True, by_hand, False, [_model("acme"), _model("nord")]
        )[2]
        sources.gateway["chat_model"] = chat_model
        shared = {APP: [GATEWAY_ROLE, *beside], wiki: [GATEWAY_ROLE]}
        return reached(roles, applications, sources, shared)

    def _row(self, *args: str, **listed: Any) -> tuple[Any, str]:
        found = self._found(*args, **listed)
        self.assertEqual(
            {app: list(rows) for app, rows in found.items()}, {APP: [GATEWAY_ROLE]}
        )
        role = found[APP][GATEWAY_ROLE]
        return _recipients(role), role["processing"][0]["models"]

    def test_the_gateway_names_whom_the_chat_model_leads_to(self):
        self.assertEqual(self._row("nord/large"), ([NORD], "provider"))
        self.assertEqual(self._row("small:1b"), ([], "instance"))

    def test_the_gateway_names_whom_another_role_at_the_site_reaches(self):
        found = self._row("small:1b", "web-app-wiki")
        self.assertEqual(found, ([ACME, NORD], "provider"))

    def test_the_gateway_names_the_list_by_hand_of_the_role(self):
        found = self._row("small:1b", by_hand={APP: [HAND]})
        self.assertEqual(found, ([HAND], "provider"))

    def test_a_site_without_the_gateway_stays_as_it_is(self):
        roles, applications, sources = _state("provider", True, None, False, [])
        roles[APP]["ai"].update(service="litellm", pinned=True)
        sources.gateway["chat_model"] = "small:1b"
        self.assertEqual(reached(roles, applications, sources, {APP: []}), {})


class TestDirectWay(unittest.TestCase):
    def _found(self, litellm: bool, by_hand: Any = None, url: str = DIRECT) -> Any:
        role = _role("provider")
        role["ai"].update(service="litellm", direct="chat.bridge")
        applications = {
            APP: {
                "legal": role,
                "services": {
                    "litellm": {"enabled": litellm, "shared": litellm},
                    "chat": {"bridge": {"enabled": True, "url": url}},
                },
            }
        }
        sources = _state("provider", litellm, by_hand, False, [_model("nord")])[2]
        roles, missing = named({APP: role}, applications, sources)
        beside = lists_in_doubt({APP: role}, applications, sources)["beside"]
        return _recipients(roles[APP]), missing, beside

    def test_the_provider_at_its_address_is_named_while_the_gateway_is_off(self):
        self.assertEqual(self._found(False), ([ACME], [], []))

    def test_the_gateway_names_its_own_providers_while_it_is_on(self):
        self.assertEqual(self._found(True), ([NORD], [], []))

    def test_an_empty_list_by_hand_does_not_hide_the_provider(self):
        self.assertEqual(self._found(False, {APP: []}), ([ACME], [], [KEY]))
        self.assertEqual(self._found(False, {APP: [HAND]}), ([HAND], [], [KEY]))

    def test_an_address_nobody_declared_stops_with_its_host_and_the_way_out(self):
        with self.assertRaisesRegex(ValueError, f"`api.globex.example`.*{KEY}"):
            self._found(False, url="https://api.globex.example/v1")

    def test_an_empty_list_answers_for_a_server_of_the_operator(self):
        found = self._found(False, {APP: []}, url="http://box:11434/v1")
        self.assertEqual(found, ([], [], []))


class TestDerived(unittest.TestCase):
    def test_the_active_providers_are_named_once_each(self):
        role, missing = _named(_model("acme"), _model("nord"), _model("acme"))
        self.assertEqual((_recipients(role), missing), ([ACME, NORD], []))
        self.assertEqual(role["ai"]["models"], "provider")
        self.assertEqual(role["processing"][1]["recipients"], [])

    def test_no_active_provider_names_nobody_and_demands_nothing(self):
        for declared in ("instance", "provider"):
            with self.subTest(declared=declared):
                role, missing = _alone(declared, True)
                self.assertEqual((_recipients(role), missing), ([], []))
                self.assertEqual(role["ai"]["models"], "instance")

    def test_a_model_marked_local_at_an_address_of_its_own_names_nobody(self):
        local = {"api_base": "http://box:1234/v1", "traits": {"local": True}}
        role, missing = _named(_model("acme", **local))
        self.assertEqual((_recipients(role), missing), ([], []))
        self.assertEqual(role["ai"]["models"], "instance")

    def test_a_mark_does_not_hide_a_provider_nobody_declared(self):
        local = {"api_base": "http://box:1234/v1", "traits": {"local": True}}
        with self.assertRaisesRegex(ValueError, "AI provider `globex` has no entry"):
            _named(_model("globex", **local))

    def test_a_mark_does_not_hide_a_provider_that_chooses_its_own(self):
        local = {"api_base": "http://pool:3001/v1", "traits": {"local": True}}
        key = "service_provider.legal.providers.svc-ai-pool"
        self.assertEqual(_named(_model("pool", **local))[1], [key])

    def test_the_mark_alone_does_not_hide_the_provider_that_answers(self):
        for address in ({}, {"api_base": "https://api.acme.example/v1"}):
            with self.subTest(address=address):
                role = _named(_model("acme", traits={"local": True}, **address))[0]
                self.assertEqual(_recipients(role), [ACME])

    def test_the_fact_sheet_leaves_host_and_evidence_out(self):
        self.assertEqual(set(_recipients(_named(_model("acme"))[0])[0]), set(ACME))

    def test_the_country_the_data_can_reach_next_stays_with_the_provider(self):
        onward = {"country": "US", "safeguard": "standard_clauses"}
        roles, applications, sources = _state(
            "instance", True, None, False, [_model("nord")]
        )
        upstreams = {"nord": {**UPSTREAMS["nord"], "onward": onward}}
        found = named(roles, applications, replace(sources, upstreams=upstreams))[0]
        self.assertEqual(_recipients(found[APP]), [{**NORD, "onward": onward}])

    def test_an_unknown_provider_stops_with_its_name(self):
        with self.assertRaisesRegex(ValueError, "AI provider `globex` has no entry"):
            _named(_model("globex"))

    def test_a_known_provider_behind_a_foreign_endpoint_stops_with_its_host(self):
        base = "https://api.acme.example/v1"
        self.assertEqual(_recipients(_named(_model("acme", api_base=base))[0]), [ACME])
        with self.assertRaisesRegex(ValueError, "`acme/large`.*`proxy.example`"):
            _named(_model("acme", api_base="https://proxy.example/v1"))


class TestByHand(unittest.TestCase):
    def test_the_entry_of_the_role_wins(self):
        by_hand = {APP: [HAND], "svc-ai-litellm": [NORD]}
        state = _state("instance", True, by_hand, False, [_model("acme")])
        role = resolved(*state)[APP]
        self.assertEqual(_recipients(role), [HAND])
        self.assertEqual(role["ai"]["models"], "provider")

    def test_every_missing_entry_is_named_at_once(self):
        roles, *rest = _state("instance", True, None, True, [])
        roles["svc-ai-demo"] = _role("provider")
        rest[0]["svc-ai-demo"] = {"services": {}}
        with self.assertRaisesRegex(KeyError, f"providers.svc-ai-demo, {GATEWAY_KEY}"):
            resolved(roles, *rest)

    def test_the_entry_of_the_gateway_role_speaks_for_every_role_behind_it(self):
        by_hand = {"svc-ai-litellm": [HAND]}
        role, missing = _named(_model("globex"), by_hand=by_hand)
        self.assertEqual((_recipients(role), missing), ([HAND], []))

    def test_an_invalid_entry_of_the_gateway_role_names_its_key(self):
        broken = {"svc-ai-litellm": [{"name": "Acme Inc.", "country": "US"}]}
        with self.assertRaisesRegex(ValueError, f"{GATEWAY_KEY}.*missing `safeguard`"):
            _named(by_hand=broken)

    def test_a_gateway_of_another_host_needs_the_entry_of_the_gateway_role(self):
        self.assertEqual(_named(remote=True)[1], [GATEWAY_KEY])
        role, missing = _named(remote=True, by_hand={"svc-ai-litellm": [HAND]})
        self.assertEqual((_recipients(role), missing), ([HAND], []))

    def test_a_provider_that_chooses_its_own_needs_its_entry(self):
        key = "service_provider.legal.providers.svc-ai-pool"
        self.assertEqual(_named(_model("pool"))[1], [key])
        role, missing = _named(
            _model("pool"), _model("acme"), by_hand={"svc-ai-pool": [HAND, ACME]}
        )
        self.assertEqual((_recipients(role), missing), ([HAND, ACME], []))


class TestEmptyByHand(unittest.TestCase):
    def test_it_does_not_outvote_a_provider_that_answers(self):
        for app in (APP, "svc-ai-litellm"):
            with self.subTest(app=app):
                role, missing = _named(_model("acme"), by_hand={app: []})
                self.assertEqual((_recipients(role), missing), ([ACME], []))

    def test_it_is_no_answer_for_the_gateway_of_another_host(self):
        self.assertEqual(_named(remote=True, by_hand={APP: []})[1], [GATEWAY_KEY])

    def test_it_declares_that_the_gateway_of_another_host_has_no_provider(self):
        role, missing = _named(remote=True, by_hand={"svc-ai-litellm": []})
        self.assertEqual((_recipients(role), missing), ([], []))

    def test_it_is_no_answer_for_a_role_that_always_sends_the_requests_on(self):
        pool, key = "svc-ai-pool", "service_provider.legal.providers.svc-ai-pool"
        empty = {pool: []}
        self.assertEqual(_named(_model("pool"), by_hand=empty)[1], [key])
        roles, *rest = _state("instance", False, empty, False, [])
        rest[0][pool] = {"services": {}}
        self.assertEqual(named({pool: roles[APP]}, *rest)[1], [key])

    def test_it_does_not_hide_an_unknown_provider(self):
        with self.assertRaisesRegex(ValueError, "AI provider `globex` has no entry"):
            _named(_model("globex"), by_hand={APP: []})


class TestListsInDoubt(unittest.TestCase):
    def _doubted(self, *models: Any, by_hand: Any, remote: bool = False) -> Any:
        return lists_in_doubt(*_state("instance", True, by_hand, remote, models))

    def test_a_list_beside_a_derived_provider_is_named(self):
        for app, key in ((APP, KEY), ("svc-ai-litellm", GATEWAY_KEY)):
            for listed in ([], [HAND], [ACME]):
                with self.subTest(app=app, listed=listed):
                    self.assertEqual(
                        self._doubted(_model("acme"), by_hand={app: listed}),
                        {"beside": [key], "alone": []},
                    )

    def test_a_list_the_deploy_needs_is_not_named(self):
        pool = "svc-ai-pool"
        for models, by_hand, remote in (
            ([_model("globex")], {"svc-ai-litellm": [HAND]}, False),
            ([_model("pool"), _model("acme")], {pool: [HAND]}, False),
            ([_model("pool"), _model("acme")], {"svc-ai-litellm": [HAND, ACME]}, False),
            ([_model("globex"), _model("acme")], {GATEWAY_ROLE: [HAND, ACME]}, False),
            ([_model("acme", **ELSEWHERE)], {"svc-ai-litellm": [HAND]}, False),
            ([], {"svc-ai-litellm": [HAND]}, True),
            ([], {APP: [HAND]}, False),
        ):
            with self.subTest(by_hand=by_hand, remote=remote):
                found = self._doubted(*models, by_hand=by_hand, remote=remote)
                self.assertEqual(found, {"beside": [], "alone": []})

    def test_a_list_the_deploy_needs_is_named_while_it_leaves_a_provider_out(self):
        for unknown in (_model("pool"), _model("globex"), _model("acme", **ELSEWHERE)):
            for models in ([unknown, _model("nord")], [_model("nord"), unknown]):
                with self.subTest(models=[model["alias"] for model in models]):
                    self.assertEqual(
                        self._doubted(*models, by_hand={"svc-ai-litellm": [HAND]}),
                        {"beside": [GATEWAY_KEY], "alone": []},
                    )

    def test_a_list_that_alone_keeps_the_ai_is_named(self):
        for listed, alone in (([HAND], [KEY]), ([], [])):
            with self.subTest(listed=listed):
                roles, applications, sources = _state(
                    "provider", False, {APP: listed}, False, []
                )
                applications[APP]["legal"] = {"ai": {"service": "litellm"}}
                self.assertEqual(
                    lists_in_doubt(roles, applications, sources),
                    {"beside": [], "alone": alone},
                )


class TestWithoutTheGateway(unittest.TestCase):
    def test_a_role_that_talks_to_a_provider_itself_needs_its_entry(self):
        for declared in ("instance", "provider"):
            for litellm in (False, "False"):
                with self.subTest(declared=declared, litellm=litellm):
                    missing = _alone(declared, litellm, _model("acme"))[1]
                    self.assertEqual(missing, [KEY])

    def test_an_unknown_provider_is_no_matter_while_no_role_uses_the_gateway(self):
        self.assertEqual(_alone("provider", False, _model("globex"))[1], [KEY])


class TestThroughAnotherRole(unittest.TestCase):
    def _led(self, broker: dict[str, Any], **listed: Any) -> tuple:
        chat = _role("provider")
        chat["ai"]["service"] = ["litellm", "broker"]
        applications = {
            APP: {"services": {"litellm": {"enabled": False}, **_BROKER_ON}},
            "svc-ai-broker": {"services": {"litellm": {"enabled": True}, **_BROKER_ON}},
        }
        return (
            {APP: chat, "svc-ai-broker": broker},
            applications,
            Sources(
                {"legal": {"providers": listed}},
                {"remote": False, "models": [_model("acme")]},
                UPSTREAMS,
                VOCABULARY,
            ),
        )

    def test_the_providers_of_that_role_are_named(self):
        role = resolved(*self._led(_role("provider")))[APP]
        self.assertEqual(_recipients(role), [ACME])
        self.assertEqual(role["ai"]["models"], "provider")

    def test_the_entry_by_hand_of_that_role_is_named(self):
        state = self._led(_role("provider"), **{"svc-ai-broker": [HAND]})
        self.assertEqual(_recipients(resolved(*state)[APP]), [HAND])

    def test_a_pin_narrows_the_gateway_alone_not_the_other_role(self):
        roles, applications, sources = self._led(_role("provider"))
        roles[APP]["ai"]["pinned"] = True
        applications[APP]["services"]["litellm"]["enabled"] = True
        sources.gateway["chat_model"] = "small:1b"
        found = resolved(roles, applications, sources)[APP]
        self.assertEqual(_recipients(found), [ACME])

    def test_a_role_without_ai_of_its_own_adds_nobody(self):
        role, missing = named(*self._led(silent()))
        self.assertEqual((_recipients(role[APP]), missing), ([], []))

    def test_a_role_nobody_declared_needs_its_entry_or_a_list_by_hand(self):
        roles, *rest = self._led(silent())
        del roles["svc-ai-broker"]
        key = "service_provider.legal.providers.svc-ai-broker"
        self.assertEqual(named(roles, *rest)[1], [key])
        roles, *rest = self._led(silent(), **{"svc-ai-broker": [HAND]})
        del roles["svc-ai-broker"]
        found, missing = named(roles, *rest)
        self.assertEqual((_recipients(found[APP]), missing), ([HAND], []))


if __name__ == "__main__":
    unittest.main()
