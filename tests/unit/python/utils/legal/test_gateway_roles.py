# covers: roles/*/meta/legal.yml roles/*/meta/services.yml roles/web-svc-legal/files/** utils/legal/**
from __future__ import annotations

import unittest
from typing import Any

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.legal.facts import in_use
from utils.legal.gateway import Sources, load_upstreams, named
from utils.legal.providers import named_by_hand
from utils.legal.vocabulary import load_vocabulary
from utils.roles.mapping import ROLE_FILE_META_LEGAL, ROLE_FILE_META_SERVICES

ANTHROPIC = {"alias": "anthropic/large", "provider": "anthropic"}
OPENROUTER = {"alias": "openrouter/large", "provider": "openrouter"}
NAMED = [
    load_upstreams(PROJECT_ROOT, load_vocabulary(PROJECT_ROOT))["anthropic"]["name"]
]


def _application(role: str, switched_on: tuple[str, ...]) -> dict[str, Any]:
    meta = PROJECT_ROOT / "roles" / role
    return {
        "legal": load_yaml(meta / ROLE_FILE_META_LEGAL),
        "services": {
            name: {"enabled": name in switched_on, "shared": True}
            for name in load_yaml(meta / ROLE_FILE_META_SERVICES)
        },
    }


def _resolve(
    app: str,
    *switched_on: str,
    beside: dict[str, tuple[str, ...]] | None = None,
    listed: dict[str, Any] | None = None,
    models: tuple[dict[str, str], ...] = (ANTHROPIC,),
    chat_model: str = ANTHROPIC["alias"],
) -> tuple[dict[str, Any], list[str]]:
    applications = {
        role: _application(role, services)
        for role, services in {app: switched_on, **(beside or {})}.items()
    }
    instance = {"legal": {"providers": listed or {}}}
    vocabulary = load_vocabulary(PROJECT_ROOT)
    roles, missing = named(
        {
            role: in_use(application, role in named_by_hand(instance))
            for role, application in applications.items()
        },
        applications,
        Sources(
            instance,
            {"remote": False, "models": list(models), "chat_model": chat_model},
            load_upstreams(PROJECT_ROOT, vocabulary),
            vocabulary,
        ),
    )
    return roles[app], missing


def _names(declaration: dict[str, Any]) -> list[str]:
    return [
        recipient["name"]
        for entry in declaration["processing"]
        if entry["purpose"] == "ai"
        for recipient in entry["recipients"]
    ]


class TestShippedDeclarations(unittest.TestCase):
    def test_a_role_led_to_a_provider_names_it(self):
        for app in (
            "svc-ai-agent-broker",
            "svc-ai-agent-orchestrator",
            "web-app-flowise",
            "web-app-hermes",
            "web-app-openwebui",
            "web-app-presenton",
            "web-svc-assistant",
        ):
            with self.subTest(app=app):
                declaration, missing = _resolve(app, "litellm")
                self.assertEqual((_names(declaration), missing), (NAMED, []))
                self.assertEqual(declaration["ai"]["models"], "provider")

    def test_a_role_that_asks_for_the_chat_model_alone_names_who_answers_it(self):
        for app in ("web-app-discourse", "web-app-worldmonitor", "web-app-zammad"):
            for chat_model, expected, models in (
                ("small:1b", [], "instance"),
                (ANTHROPIC["alias"], NAMED, "provider"),
            ):
                with self.subTest(app=app, chat_model=chat_model):
                    declaration, missing = _resolve(
                        app,
                        "litellm",
                        models=(ANTHROPIC, OPENROUTER),
                        chat_model=chat_model,
                    )
                    self.assertEqual((_names(declaration), missing), (expected, []))
                    self.assertEqual(declaration["ai"]["models"], models)
                    self.assertTrue(declaration["ai"]["interaction"])

    def test_a_role_that_offers_every_model_names_every_provider(self):
        declaration, _ = _resolve(
            "web-app-openwebui",
            "litellm",
            models=(ANTHROPIC, OPENROUTER),
            chat_model="small:1b",
        )
        self.assertEqual(len(_names(declaration)), 2)

    def test_the_interface_of_the_gateway_names_the_provider_without_being_one(self):
        declaration, missing = _resolve("web-app-litellm", "litellm")
        self.assertEqual((_names(declaration), missing), (NAMED, []))
        self.assertEqual(declaration["ai"]["models"], "none")

    def test_a_chat_that_reaches_the_gateway_through_the_broker_names_the_provider(
        self,
    ):
        broker = {"svc-ai-agent-broker": ("litellm",)}
        declaration, missing = _resolve(
            "web-app-openwebui", "agent-broker", beside=broker
        )
        self.assertEqual((_names(declaration), missing), (NAMED, []))
        self.assertEqual(declaration["ai"]["models"], "provider")

    def test_an_assistant_that_runs_through_the_chat_names_what_the_chat_reaches(self):
        for services, expected in ((("litellm",), NAMED), ((), [])):
            with self.subTest(chat=services):
                declaration, missing = _resolve(
                    "web-app-nextcloud",
                    "openwebui",
                    beside={"web-app-openwebui": services},
                )
                self.assertEqual((_names(declaration), missing), (expected, []))
                self.assertTrue(declaration["ai"]["interaction"])

    def test_a_role_without_a_model_of_its_own_has_no_ai_without_the_gateway(self):
        for app in ("web-svc-assistant", "web-app-openwebui", "web-app-flowise"):
            with self.subTest(app=app):
                declaration, missing = _resolve(app)
                self.assertEqual((_names(declaration), missing), ([], []))
                self.assertEqual(declaration["ai"]["models"], "none")

    def test_a_flow_builder_on_local_models_alone_names_nobody_and_keeps_its_ai(
        self,
    ):
        declaration, missing = _resolve(
            "web-app-flowise", "ollama", beside={"svc-ai-ollama": ("ollama",)}
        )
        self.assertEqual((_names(declaration), missing), ([], []))
        self.assertEqual(declaration["ai"]["models"], "instance")

    def test_a_list_by_hand_is_named_without_the_gateway(self):
        hand = [{"name": "Chosen by hand", "country": "DE"}]
        for app in ("web-app-discourse", "web-app-flowise", "web-app-openwebui"):
            with self.subTest(app=app):
                declaration, missing = _resolve(app, listed={app: hand})
                self.assertEqual(
                    (_names(declaration), missing), (["Chosen by hand"], [])
                )
                self.assertEqual(declaration["ai"]["models"], "provider")

    def test_an_empty_list_does_not_keep_an_ai_that_is_off(self):
        for app in ("web-app-discourse", "web-app-flowise", "web-app-openwebui"):
            with self.subTest(app=app):
                declaration, missing = _resolve(app, listed={app: []})
                self.assertEqual((_names(declaration), missing), ([], []))
                self.assertFalse(declaration["ai"]["interaction"])

    def test_hermes_demands_an_entry_only_while_its_dashboard_takes_a_provider(self):
        declaration, missing = _resolve("web-app-hermes")
        self.assertEqual(missing, [])
        self.assertFalse(declaration["ai"]["interaction"])
        self.assertEqual(
            _resolve("web-app-hermes", "webui")[1],
            ["service_provider.legal.providers.web-app-hermes"],
        )

    def test_presenton_demands_an_entry_without_the_gateway(self):
        self.assertEqual(
            _resolve("web-app-presenton")[1],
            ["service_provider.legal.providers.web-app-presenton"],
        )


if __name__ == "__main__":
    unittest.main()
