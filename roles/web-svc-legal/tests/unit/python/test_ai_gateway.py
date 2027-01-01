from __future__ import annotations

import copy
import json
import unittest
import unittest.mock as mock
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.filter.core import FilterModule
from ansible.plugins.loader import lookup_loader
from ansible.plugins.test.core import TestModule as JinjaTests
from babel import Locale
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from plugins.lookup.legal_lists_in_doubt import LookupModule as Doubted
from plugins.lookup.legal_pages import LookupModule as Pages
from plugins.lookup.legal_undeclared import LookupModule as Undeclared
from tests.unit.python.utils.legal._fixtures import DOMAINS, INSTANCE, applications
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.legal.gateway import GATEWAY_ROLE, load_upstreams
from utils.legal.pages.sources import texts
from utils.legal.vocabulary import load_vocabulary
from utils.roles.mapping import ROLE_FILE_META_LEGAL, ROLE_FILE_VARS_MAIN

APP = "web-app-chat"
OTHER = "web-app-gitea"
SITE = DOMAINS[APP]
VOCABULARY = load_vocabulary(PROJECT_ROOT)
UPSTREAMS = load_upstreams(PROJECT_ROOT, VOCABULARY)
ANTHROPIC = UPSTREAMS["anthropic"]["name"]
POOL_KEY = "service_provider.legal.providers.svc-ai-freellmapi"
TEXTS = texts(PROJECT_ROOT)
NOBODY = TEXTS["en"]["recipient_models_instance"]
MODELS = [
    {"alias": "openai/large", "provider": "openai"},
    {"alias": "anthropic/large", "provider": "anthropic"},
    {"alias": "mock/deterministic", "provider": "mock"},
]
LOCAL_MODEL = "small:1b"
RENDERED = (
    "LITELLM_GATEWAY_HOST",
    "LITELLM_GATEWAY_REMOTE",
    "LITELLM_FREELLMAPI_BACKEND",
    "AI_FREELLMAPI_MODELS",
    "AI_MOCK_PROVIDER",
    "AI_REMOTE_ALIASES",
    "LITELLM_GATEWAY_MODEL",
    "LITELLM_LOCAL_CHAT_MODEL",
    "LITELLM_CHAT_MODEL",
    "LEGAL_AI_KEYED_PROVIDERS",
    "LEGAL_AI_GATEWAY",
)


def _gateway(
    keys: dict[str, str],
    pool: bool = False,
    host: str = "",
    stored: bool = True,
    backends: tuple[str, ...] = (),
) -> dict[str, Any]:
    config: dict[str, Any] = {
        "services.litellm.gateway_host": host,
        "services.litellm.gateway_model": "model-of-the-gateway-host",
        "services.ollama.preload_models": [{"alias": LOCAL_MODEL}],
        "services.litellm.remote_models": MODELS,
        "services.litellm.freellmapi.alias": "freellmapi/auto",
        "services.litellm.freellmapi.model": "auto",
        "services.litellm.freellmapi.context": 32768,
        "services.litellm.freellmapi.traits": {},
        "services.litellm.freellmapi.include_in_auto": False,
        "services.freellmapi.enabled": pool,
        "services.freellmapi.shared": pool,
        "secrets.credentials": {
            "master_key": "fixture",
            **{
                f"{name}_api_key": keys.get(name, "")
                for name in ("openai", "anthropic", "openrouter")
            },
        },
    }

    def lookup(kind: str, *terms: Any) -> Any:
        if kind == "users":
            return {"tokens": {"svc-ai-freellmapi": "fixture" if stored else ""}}
        if kind == "api_enabled":
            return bool(keys.get(terms[0]))
        if kind == "container_url":
            return "http://freellmapi:3001"
        return config[terms[1]]

    environment = NativeEnvironment(undefined=StrictUndefined, autoescape=False)
    environment.filters.update(FilterModule().filters())
    environment.tests.update(JinjaTests().tests())
    source = {
        **load_yaml(PROJECT_ROOT / "group_vars/all/16_ai.yml"),
        **load_yaml(PROJECT_ROOT / "roles/web-svc-legal" / ROLE_FILE_VARS_MAIN),
    }
    values: dict[str, Any] = {"lookup": lookup, "LITELLM_BACKEND_ROLES": backends}

    def rendered(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: rendered(entry) for key, entry in value.items()}
        return environment.from_string(value).render(**values)

    for name in RENDERED:
        values[name] = rendered(source[name])
    return values["LEGAL_AI_GATEWAY"]


def _applications(served: bool) -> dict[str, Any]:
    apps = applications()
    apps[APP]["services"]["litellm"] = {"enabled": served, "shared": served}
    apps[APP]["legal"]["ai"]["service"] = "litellm"
    apps[APP]["legal"]["processing"] = [
        {
            "purpose": "ai",
            "data": ["content"],
            "basis": "contract",
            "retention": "account",
            "recipients": "instance",
            "evidence": "https://chat.example.org",
        }
    ]
    return apps


def _instance(providers: dict[str, Any] | None = None) -> dict[str, Any]:
    instance = copy.deepcopy(INSTANCE)
    instance["legal"]["providers"] = providers or {}
    return instance


def _page(
    apps: dict[str, Any], gateway: dict[str, Any], providers: Any, lang: str = "en"
) -> dict[str, str]:
    documents = Pages().run(
        [],
        variables={"playbook_dir": str(PROJECT_ROOT)},
        applications=apps,
        deployed=[app for app in (APP, OTHER) if "litellm" in apps[app]["services"]],
        domains=DOMAINS,
        instance=_instance(providers),
        statistics=None,
        popup=True,
        gateway=gateway,
    )[0]
    return {
        part["id"]: json.dumps(part, ensure_ascii=False)
        for part in documents["privacy"][lang]["sections"]
    }


def _onward(provider: str, lang: str) -> dict[str, str]:
    entry = UPSTREAMS[provider]
    onward = entry["onward"]
    return {
        "name": entry["name"],
        "country": Locale.parse(lang).territories[onward["country"]],
        "safeguard": TEXTS[lang][f"safeguard_{onward['safeguard']}"],
    }


def _transfers(page: dict[str, str]) -> list[list[str]]:
    rows = json.loads(page["instance"])["blocks"][-1]["rows"]
    return [[row[0], *row[2:4]] for row in rows]


def _privacy(gateway: dict[str, Any], providers: Any = None) -> dict[str, str]:
    return _page(_applications(True), gateway, providers)


def _asked(
    lookup: Any, apps: dict[str, Any], gateway: dict[str, Any], providers: Any
) -> Any:
    source = mock.Mock(run=mock.Mock(return_value=[apps]))
    with mock.patch.object(lookup_loader, "get", return_value=source):
        return lookup.run(
            [],
            variables={"group_names": [APP], "playbook_dir": str(PROJECT_ROOT)},
            instance=_instance(providers),
            gateway=gateway,
        )[0]


def _missing(
    apps: dict[str, Any], gateway: dict[str, Any], providers: Any
) -> list[str]:
    return _asked(Undeclared(), apps, gateway, providers)


def _undeclared(gateway: dict[str, Any], providers: Any = None) -> list[str]:
    return _missing(_applications(True), gateway, providers)


class TestAiProvidersOnThePrivacyPage(unittest.TestCase):
    def test_a_provider_with_a_key_is_named_and_one_without_is_not(self) -> None:
        gateway = _gateway({"anthropic": "fixture"})
        page = _privacy(gateway)
        for anchor in (SITE, "instance"):
            with self.subTest(section=anchor):
                self.assertIn(ANTHROPIC, page[anchor])
                self.assertNotIn("OpenAI", page[anchor])
        self.assertEqual({row[0] for row in _transfers(page)}, {ANTHROPIC})
        self.assertEqual(_undeclared(gateway), [])

    def test_a_company_in_ireland_says_where_the_data_can_go_next(self) -> None:
        apps = _applications(True)
        for provider in ("openai", "anthropic"):
            entry = UPSTREAMS[provider]
            self.assertIn(entry["country"], VOCABULARY["eea"])
            for lang, words in TEXTS.items():
                with self.subTest(provider=provider, lang=lang):
                    page = _page(apps, _gateway({provider: "fixture"}), None, lang)
                    facts = _onward(provider, lang)
                    self.assertEqual(
                        json.loads(page[SITE])["blocks"][-1]["text"],
                        words["privacy_site_onward"].format_map(facts),
                    )
                    self.assertIn(
                        [facts["name"], entry["onward"]["country"], facts["safeguard"]],
                        _transfers(page),
                    )

    def test_without_a_key_the_page_says_that_nothing_leaves(self) -> None:
        gateway = _gateway({})
        page = _privacy(gateway)
        self.assertIn(NOBODY, page[SITE])
        self.assertNotIn("Anthropic", page["instance"])
        self.assertEqual(_undeclared(gateway), [])

    def test_the_interface_of_the_gateway_says_that_nothing_leaves(self) -> None:
        apps = _applications(True)
        apps[APP]["legal"]["ai"] = {
            "interaction": False,
            "synthetic": False,
            "models": "none",
        }
        self.assertIn(NOBODY, _page(apps, _gateway({}), None)[SITE])
        named = _page(apps, _gateway({"anthropic": "fixture"}), None)
        self.assertIn(ANTHROPIC, named[SITE])

    def test_a_role_pinned_to_the_chat_model_names_who_answers_it(self) -> None:
        apps = _applications(True)
        apps[OTHER] = copy.deepcopy(apps[APP])
        apps[APP]["legal"]["ai"]["pinned"] = True
        apps[GATEWAY_ROLE] = {
            "legal": load_yaml(
                PROJECT_ROOT / "roles" / GATEWAY_ROLE / ROLE_FILE_META_LEGAL
            ),
            "services": {"litellm": {"enabled": True, "shared": True}},
        }
        keys = {"openai": "fixture", "anthropic": "fixture"}
        remote = _page(apps, _gateway(keys), None)
        self.assertIn(GATEWAY_ROLE, remote[SITE])
        self.assertIn("OpenAI", remote[SITE])
        self.assertNotIn("Anthropic", remote[SITE])
        local = _page(apps, _gateway(keys, backends=("svc-ai-ollama",)), None)
        self.assertEqual(local[SITE].count(NOBODY), 2)
        self.assertNotIn("OpenAI", local[SITE])
        self.assertNotIn("Anthropic", local[SITE])
        for page in (remote, local):
            self.assertNotIn(NOBODY, page[DOMAINS[OTHER]])
            for anchor in (DOMAINS[OTHER], "instance"):
                self.assertIn("Anthropic", page[anchor])

    def test_a_key_without_a_model_names_nobody(self) -> None:
        self.assertIn(NOBODY, _privacy(_gateway({"openrouter": "fixture"}))[SITE])

    def test_the_entry_by_hand_wins(self) -> None:
        by_hand = {APP: [{"name": "Chosen by hand", "country": "DE"}]}
        page = _privacy(_gateway({"anthropic": "fixture"}), by_hand)
        self.assertIn("Chosen by hand", page[SITE])
        self.assertNotIn("Anthropic", page[SITE])

    def test_an_empty_entry_by_hand_does_not_hide_a_provider_with_a_key(self) -> None:
        gateway = _gateway({"anthropic": "fixture"})
        page = _privacy(gateway, {APP: []})
        self.assertIn(ANTHROPIC, page[SITE])
        self.assertNotIn(NOBODY, page[SITE])

    def test_the_deploy_learns_which_lists_by_hand_stand_beside_a_provider(
        self,
    ) -> None:
        gateway = _gateway({"anthropic": "fixture"})
        key = f"service_provider.legal.providers.{APP}"
        found = _asked(Doubted(), _applications(True), gateway, {APP: []})
        self.assertEqual(found, {"beside": [key], "alone": []})
        by_hand = {APP: [{"name": "Chosen by hand", "country": "DE"}]}
        found = _asked(Doubted(), _applications(False), gateway, by_hand)
        self.assertEqual(found, {"beside": [], "alone": [key]})

    def test_the_entry_by_hand_is_named_while_the_gateway_is_off(self) -> None:
        by_hand = {APP: [{"name": "Chosen by hand", "country": "DE"}]}
        gateway = _gateway({"anthropic": "fixture"})
        page = _page(_applications(False), gateway, by_hand)
        self.assertIn("Chosen by hand", page[SITE])
        self.assertNotIn("Anthropic", page["instance"])
        silent = _page(_applications(False), gateway, None)
        self.assertNotIn("Chosen by hand", json.dumps(silent))

    def test_a_broken_entry_by_hand_stops_the_check_while_the_gateway_is_off(
        self,
    ) -> None:
        broken = {APP: [{"name": "Chosen by hand", "country": "US"}]}
        with self.assertRaisesRegex(AnsibleError, "missing `safeguard`"):
            _missing(_applications(False), _gateway({}), broken)

    def test_an_unknown_provider_stops_both_lookups_with_its_name(self) -> None:
        gateway = {
            "remote": False,
            "models": [{"alias": "globex/large", "provider": "globex"}],
        }
        for run in (_privacy, _undeclared):
            with (
                self.subTest(run=run.__name__),
                self.assertRaisesRegex(AnsibleError, "AI provider `globex`"),
            ):
                run(gateway)

    def test_the_pool_that_picks_its_own_providers_needs_its_entry(self) -> None:
        gateway = _gateway({}, pool=True)
        for providers in (None, {"svc-ai-freellmapi": []}):
            with self.subTest(providers=providers):
                self.assertEqual(_undeclared(gateway, providers), [POOL_KEY])
                with self.assertRaisesRegex(AnsibleError, POOL_KEY):
                    _privacy(gateway, providers)
        by_hand = {"svc-ai-freellmapi": [{"name": "Pool member", "country": "DE"}]}
        self.assertEqual(_undeclared(gateway, by_hand), [])
        self.assertIn("Pool member", _privacy(gateway, by_hand)[SITE])

    def test_the_pool_needs_its_entry_before_its_deploy_stored_a_token(self) -> None:
        gateway = _gateway({}, pool=True, stored=False)
        self.assertEqual(_undeclared(gateway), [POOL_KEY])
        by_hand = {"svc-ai-freellmapi": [{"name": "Pool member", "country": "DE"}]}
        self.assertIn("Pool member", _privacy(gateway, by_hand)[SITE])

    def test_a_token_left_over_from_a_pool_names_nobody(self) -> None:
        gateway = _gateway({}, pool=False)
        self.assertEqual(_undeclared(gateway), [])
        self.assertIn(NOBODY, _privacy(gateway)[SITE])

    def test_the_gateway_of_another_host_asks_for_one_entry(self) -> None:
        self.assertEqual(
            _undeclared(_gateway({}, host="gateway-host")),
            ["service_provider.legal.providers.svc-ai-litellm"],
        )


if __name__ == "__main__":
    unittest.main()
