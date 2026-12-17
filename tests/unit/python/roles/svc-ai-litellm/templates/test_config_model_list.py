"""The gateway config publishes one alias per model, whichever backend serves it.

``config.yaml.j2`` is where the two local backends meet: Ollama pulls a model
under the alias and LM Studio under its own hub name, and both must surface to
consumers as the same ``model_name``. A wrong accessor or a missing de-duplicate
condition does not fail the render, it publishes a route nothing answers, so the
template is rendered here rather than read.
"""

from __future__ import annotations

import json
import unittest

import yaml
from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.litellm.ai_models import ai_models
from plugins.filter.litellm.key_pool import (
    litellm_key_counts,
    litellm_key_pools,
    litellm_key_retry_policies,
)
from plugins.filter.litellm.model_routes import litellm_model_routes
from plugins.filter.litellm.quota_plan import CATEGORIES, litellm_fallbacks
from plugins.filter.merge.with_defaults import merge_with_defaults
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_MODELS, ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

TEMPLATE = PROJECT_ROOT / "roles/svc-ai-litellm/templates/config.yaml.j2"
OPENROUTER_BASE = "https://openrouter.ai/api/v1"  # nocheck: url
MANIFEST = load_yaml(PROJECT_ROOT / "roles/svc-ai-litellm" / ROLE_FILE_META_MODELS)
SHIPPED_ROUTING = load_yaml(
    PROJECT_ROOT / "roles/svc-ai-litellm" / ROLE_FILE_META_SERVICES
)["litellm"]["routing"]
REMOTE_MODELS = ai_models(MANIFEST, kind="remote")
BONSAI = {
    "alias": "openrouter/ternary-bonsai-2-27b",
    "model": "openrouter/prism-ml/ternary-bonsai-2-27b",
    "provider": "openrouter",
}

MOCK = {
    "alias": "mock/deterministic",
    "provider": "mock",
    "context": 131072,
    "response": "pong",
}

SHARED = {"alias": "qwen2.5:0.5b", "name": "qwen2.5-0.5b-instruct"}
OLLAMA_ONLY = {"alias": "llama3:latest", "name": "llama-3.2-3b-instruct"}
LMSTUDIO_ONLY = {"alias": "mistral:latest", "name": "mistral-7b-instruct-v0.3"}

OLLAMA_URL = "http://ollama:11434"
LMSTUDIO_URL = "http://lmstudio:1234"

CHAIN = list(CATEGORIES)

UI_SSO_GROUP = "/roles/web-app-litellm/administrator"
UI_SSO_CLAIM = "groups"


def _ansible_bool(value):
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "on", "1")
    return bool(value)


def _stub_lookup(ollama_models, lmstudio_models):
    def lookup(kind, role, path, *args):
        if (kind, path) == ("config", "services.ollama.preload_models"):
            return ollama_models
        if (kind, path) == ("config", "services.lmstudio.preload_models"):
            return lmstudio_models
        raise AssertionError(f"unexpected lookup({kind!r}, {role!r}, {path!r})")

    return lookup


def _environment():
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = _ansible_bool
    env.filters["to_json"] = json.dumps
    env.filters["litellm_model_routes"] = litellm_model_routes
    env.filters["litellm_key_retry_policies"] = litellm_key_retry_policies
    env.filters["litellm_fallbacks"] = litellm_fallbacks
    return env


def _key_vars(keys, key_plan):
    pools = {
        name: [key] if isinstance(key, str) else list(key) for name, key in keys.items()
    }
    counts = litellm_key_counts(
        litellm_key_pools(
            {name: pool[0] for name, pool in pools.items()},
            {name: pool[1:] for name, pool in pools.items()},
        )
    )
    unranked = {name: [{"index": i} for i in range(n)] for name, n in counts.items()}
    return {
        "LITELLM_SERVED_PROVIDERS": [name for name, pool in pools.items() if any(pool)]
        + [MOCK["provider"]],
        "LITELLM_PROVIDER_KEY_COUNTS": counts,
        "LITELLM_KEY_PLAN": key_plan or unranked,
    }


def render(
    *,
    ollama=(),
    lmstudio=(),
    keys=None,
    remote_models=REMOTE_MODELS,
    router_alias="",
    measured_speed=None,
    logo_url="",
    ui_sso=False,
    audio_routes=(),
    key_plan=None,
    chain=None,
    key_watch=False,
):
    """The rendered config as a parsed mapping.

    Args:
        ollama: preload entries svc-ai-ollama declares; empty means not deployed.
        lmstudio: preload entries svc-ai-lmstudio declares; empty means not deployed.
        keys: provider -> key value, or list of key values for a pooled
            provider; a provider absent from it stays unkeyed.
        remote_models: the remote models in effect, as ``ai_models`` lists them.
        router_alias: the router's alias; empty publishes no router route, which
            is what every case that predates the router expects.
        measured_speed: alias -> tokens per second from the last deploy's
            measurement; empty means nothing has been measured yet.
        logo_url: LITELLM_UI_LOGO_URL; empty while the admin UI shows no corporate logo.
        ui_sso: LITELLM_UI_SSO; whether the admin UI signs in through Keycloak.
        audio_routes: LITELLM_AUDIO_ROUTES; empty while svc-ai-speech is not
            deployed.
        key_plan: LITELLM_KEY_PLAN; None lists every key unranked.
        chain: LITELLM_ROUTING.chain; None is the role's default order.
        key_watch: LITELLM_KEY_WATCH_ENABLED; whether the key watcher runs.
    """
    rendered = (
        _environment()
        .from_string(read_text(str(TEMPLATE)))
        .render(
            **_key_vars(keys or {}, key_plan),
            LITELLM_OLLAMA_BACKEND=str(bool(ollama)),
            LITELLM_LMSTUDIO_BACKEND=str(bool(lmstudio)),
            lookup=_stub_lookup(list(ollama), list(lmstudio)),
            OLLAMA_BASE_LOCAL_URL=OLLAMA_URL,
            LMSTUDIO_BASE_LOCAL_URL=LMSTUDIO_URL,
            AI_MOCK_PROVIDER=MOCK["provider"],
            LITELLM_MAX_OUTPUT_TOKENS=512,
            LITELLM_UPSTREAM_TIMEOUT=60,
            LITELLM_REMOTE_MODELS=list(remote_models),
            LITELLM_ROUTER_ALIAS=router_alias,
            LITELLM_MEASURED_SPEED=measured_speed or {},
            LITELLM_UI_LOGO_URL=logo_url,
            LITELLM_UI_SSO=str(ui_sso),
            LITELLM_UI_SSO_GROUP=UI_SSO_GROUP,
            RBAC={"GROUP": {"CLAIM": UI_SSO_CLAIM}},
            LITELLM_AUDIO_ROUTES=list(audio_routes),
            LITELLM_ROUTING={**SHIPPED_ROUTING, "chain": list(chain or CHAIN)},
            LITELLM_KEY_WATCH_ENABLED=str(key_watch),
        )
    )
    return yaml.safe_load(
        rendered
    )  # nocheck: direct-yaml - parses this test's own render


def routes(config) -> dict:
    return {
        entry["model_name"]: entry["litellm_params"]
        for entry in (config.get("model_list") or [])
    }


class TestOllamaOnly(unittest.TestCase):
    def test_every_alias_is_published_against_the_ollama_backend(self) -> None:
        published = routes(render(ollama=[SHARED, OLLAMA_ONLY]))
        self.assertEqual(set(published), {SHARED["alias"], OLLAMA_ONLY["alias"]})
        self.assertEqual(
            published[SHARED["alias"]]["model"], f"ollama/{SHARED['alias']}"
        )
        self.assertEqual(published[SHARED["alias"]]["api_base"], OLLAMA_URL)


class TestContextWindow(unittest.TestCase):
    def test_a_declared_window_reaches_ollama_and_the_model_info(self) -> None:
        config = render(ollama=[{**SHARED, "context": 32768}])
        entry = (config.get("model_list") or [])[0]
        self.assertEqual(entry["litellm_params"]["num_ctx"], 32768)
        self.assertEqual(entry["model_info"]["max_input_tokens"], 32768)

    def test_a_remote_model_publishes_its_window_without_num_ctx(self) -> None:
        config = render(
            keys={"openrouter": "sk-or"}, remote_models=[{**BONSAI, "context": 128000}]
        )
        entry = (config.get("model_list") or [])[0]
        self.assertEqual(entry["model_info"]["max_input_tokens"], 128000)
        self.assertNotIn("num_ctx", entry["litellm_params"])

    def test_a_model_without_a_window_publishes_none(self) -> None:
        entry = (render(ollama=[SHARED]).get("model_list") or [])[0]
        self.assertNotIn("num_ctx", entry["litellm_params"])
        self.assertNotIn("model_info", entry)


class TestLmstudioOnly(unittest.TestCase):
    def test_the_alias_is_published_against_the_lmstudio_name(self) -> None:
        published = routes(render(lmstudio=[SHARED, LMSTUDIO_ONLY]))
        self.assertEqual(set(published), {SHARED["alias"], LMSTUDIO_ONLY["alias"]})
        self.assertEqual(
            published[SHARED["alias"]]["model"], f"openai/{SHARED['name']}"
        )
        self.assertEqual(published[SHARED["alias"]]["api_base"], f"{LMSTUDIO_URL}/v1")

    def test_an_alias_reaches_the_same_name_ollama_would_publish(self) -> None:
        self.assertEqual(
            set(routes(render(lmstudio=[SHARED]))),
            set(routes(render(ollama=[SHARED]))),
        )


class TestBothBackends(unittest.TestCase):
    def test_a_shared_alias_is_published_once_and_routed_to_ollama(self) -> None:
        published = routes(
            render(ollama=[SHARED, OLLAMA_ONLY], lmstudio=[SHARED, LMSTUDIO_ONLY])
        )
        self.assertEqual(
            set(published),
            {SHARED["alias"], OLLAMA_ONLY["alias"], LMSTUDIO_ONLY["alias"]},
        )
        self.assertEqual(published[SHARED["alias"]]["api_base"], OLLAMA_URL)
        self.assertEqual(
            published[LMSTUDIO_ONLY["alias"]]["api_base"], f"{LMSTUDIO_URL}/v1"
        )


class TestUiTheme(unittest.TestCase):
    def test_a_logo_url_reaches_the_ui_theme_config(self) -> None:
        url = "https://cdn.example/roles/web-app-litellm/latest/img/design/logo.svg"
        settings = render(logo_url=url)["litellm_settings"]
        self.assertEqual(settings["ui_theme_config"], {"logo_url": url})
        self.assertTrue(settings["drop_params"])

    def test_without_a_logo_url_the_ui_theme_config_is_absent(self) -> None:
        self.assertNotIn("ui_theme_config", render()["litellm_settings"])


class TestUiAccessMode(unittest.TestCase):
    def test_sso_admits_only_the_administrator_group(self) -> None:
        self.assertEqual(
            render(ui_sso=True)["general_settings"]["ui_access_mode"],
            {
                "type": "restricted_sso_group",
                "restricted_sso_group": UI_SSO_GROUP,
                "sso_group_jwt_field": UI_SSO_CLAIM,
            },
        )

    def test_without_sso_the_ui_access_mode_is_absent(self) -> None:
        self.assertNotIn("ui_access_mode", render()["general_settings"])


class TestSpendLogs(unittest.TestCase):
    def test_spend_logs_keep_the_usage_but_no_prompt_or_reply(self) -> None:
        settings = render()["general_settings"]
        self.assertIs(settings.get("store_prompts_in_spend_logs"), False)
        self.assertNotIn("disable_spend_logs", settings)


class TestNoBackend(unittest.TestCase):
    def test_the_model_list_is_empty(self) -> None:
        self.assertEqual(render()["model_list"], [])

    def test_one_provider_key_alone_publishes_its_route(self) -> None:
        published = routes(render(keys={"openrouter": "sk-or-test"}))
        self.assertEqual(set(published), {"openrouter/auto"})
        self.assertEqual(
            published["openrouter/auto"]["api_key"], "os.environ/OPENROUTER_API_KEY"
        )

    def test_each_keyed_provider_gets_its_own_route(self) -> None:
        published = routes(
            render(keys={"openai": "sk-test", "anthropic": "sk-ant-test"})
        )
        self.assertEqual(
            set(published),
            {
                model["alias"]
                for model in REMOTE_MODELS
                if model["provider"] in ("openai", "anthropic")
            },
        )

    def test_an_unkeyed_provider_publishes_nothing(self) -> None:
        self.assertEqual(render(keys={"openai": ""})["model_list"], [])


class TestConfiguredRemoteModels(unittest.TestCase):
    def test_openrouter_transport_keeps_the_upstream_namespace_and_credential_owner(
        self,
    ) -> None:
        declaration = {
            "alias": "openrouter/free",
            "model": "openai/openrouter/free",
            "provider": "openrouter",
            "api_base": OPENROUTER_BASE,
            "traits": {"local": False},
        }
        config = render(keys={"openrouter": "sk-or-test"}, remote_models=[declaration])
        entry = config["model_list"][0]
        params = entry["litellm_params"]
        self.assertEqual(entry["model_name"], "openrouter/free")
        self.assertEqual(params["model"], "openai/openrouter/free")
        self.assertEqual(params["api_base"], OPENROUTER_BASE)
        self.assertEqual(params["api_key"], "os.environ/OPENROUTER_API_KEY")
        self.assertIs(entry["model_info"]["traits"]["local"], False)

    def test_explicit_endpoint_requires_an_explicit_locality(self) -> None:
        with self.assertRaisesRegex(ValueError, "traits.local"):
            render(
                keys={"openrouter": "sk-or-test"},
                remote_models=[{**BONSAI, "api_base": OPENROUTER_BASE}],
            )

    def test_empty_endpoint_is_not_silently_replaced_by_a_vendor_default(self) -> None:
        for value in ("", None, 123):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "api_base"),
            ):
                render(
                    keys={"openrouter": "sk-or-test"},
                    remote_models=[
                        {**BONSAI, "api_base": value, "traits": {"local": False}}
                    ],
                )

    def test_shipped_openrouter_auto_uses_the_compatible_transport(self) -> None:
        config = render(keys={"openrouter": "sk-or-test"})
        entry = config["model_list"][0]
        self.assertEqual(entry["litellm_params"]["model"], "openai/openrouter/auto")
        self.assertEqual(entry["litellm_params"]["api_base"], OPENROUTER_BASE)
        self.assertIs(entry["model_info"]["traits"]["local"], False)

    def test_an_added_model_shares_its_provider_key(self) -> None:
        published = routes(
            render(
                keys={"openrouter": "sk-or-test"},
                remote_models=[*REMOTE_MODELS, BONSAI],
            )
        )
        self.assertEqual(set(published), {"openrouter/auto", BONSAI["alias"]})
        self.assertEqual(published[BONSAI["alias"]]["model"], BONSAI["model"])
        self.assertEqual(
            published[BONSAI["alias"]]["api_key"], "os.environ/OPENROUTER_API_KEY"
        )

    def test_an_inventory_drops_shipped_models_with_null_and_adds_its_own(self) -> None:
        merged = merge_with_defaults(
            {"svc-ai-litellm": {"models": MANIFEST}},
            {
                "svc-ai-litellm": {
                    "models": {
                        **dict.fromkeys(MANIFEST),
                        "bonsai": {"kind": "remote", "purpose": "chat", **BONSAI},
                    }
                }
            },
        )
        published = routes(
            render(
                keys={"openrouter": "sk-or-test"},
                remote_models=ai_models(
                    merged["svc-ai-litellm"]["models"], kind="remote"
                ),
            )
        )
        self.assertEqual(set(published), {BONSAI["alias"]})

    def test_an_inventory_key_overrides_one_field_and_keeps_the_rest(self) -> None:
        shipped = next(iter(MANIFEST))
        merged = merge_with_defaults(
            {"svc-ai-litellm": {"models": MANIFEST}},
            {"svc-ai-litellm": {"models": {shipped: {"context": 4242}}}},
        )
        [first, *_] = ai_models(merged["svc-ai-litellm"]["models"], kind="remote")
        self.assertEqual(first, {**REMOTE_MODELS[0], "context": 4242})


if __name__ == "__main__":
    unittest.main()
