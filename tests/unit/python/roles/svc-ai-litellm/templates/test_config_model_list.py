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
from pathlib import Path

import yaml
from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.litellm.ai_models import ai_models
from plugins.filter.litellm.key_pool import (
    litellm_key_counts,
    litellm_key_pools,
    litellm_key_retry_policies,
)
from plugins.filter.litellm.model_routes import litellm_model_routes
from plugins.filter.merge.with_defaults import merge_with_defaults
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_MODELS, ROLE_FILE_META_VOLUMES

from . import PROJECT_ROOT

TEMPLATE = PROJECT_ROOT / "roles/svc-ai-litellm/templates/config.yaml.j2"
OPENROUTER_BASE = "https://openrouter.ai/api/v1"  # nocheck: url
MANIFEST = load_yaml(PROJECT_ROOT / "roles/svc-ai-litellm" / ROLE_FILE_META_MODELS)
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
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = _ansible_bool
    env.filters["to_json"] = json.dumps
    env.filters["litellm_model_routes"] = litellm_model_routes
    env.filters["litellm_key_retry_policies"] = litellm_key_retry_policies
    pools = {
        name: [key] if isinstance(key, str) else list(key)
        for name, key in (keys or {}).items()
    }
    rendered = env.from_string(read_text(str(TEMPLATE))).render(
        LITELLM_OLLAMA_BACKEND=str(bool(ollama)),
        LITELLM_LMSTUDIO_BACKEND=str(bool(lmstudio)),
        lookup=_stub_lookup(list(ollama), list(lmstudio)),
        OLLAMA_BASE_LOCAL_URL=OLLAMA_URL,
        LMSTUDIO_BASE_LOCAL_URL=LMSTUDIO_URL,
        AI_MOCK_PROVIDER=MOCK["provider"],
        LITELLM_MAX_OUTPUT_TOKENS=512,
        LITELLM_UPSTREAM_TIMEOUT=60,
        LITELLM_REMOTE_MODELS=list(remote_models),
        LITELLM_SERVED_PROVIDERS=[name for name, pool in pools.items() if any(pool)]
        + [MOCK["provider"]],
        LITELLM_PROVIDER_KEY_COUNTS=litellm_key_counts(
            litellm_key_pools(
                {name: pool[0] for name, pool in pools.items()},
                {name: pool[1:] for name, pool in pools.items()},
            )
        ),
        LITELLM_ROUTER_ALIAS=router_alias,
        LITELLM_MEASURED_SPEED=measured_speed or {},
        LITELLM_UI_LOGO_URL=logo_url,
        LITELLM_UI_SSO=str(ui_sso),
        LITELLM_UI_SSO_GROUP=UI_SSO_GROUP,
        RBAC={"GROUP": {"CLAIM": UI_SSO_CLAIM}},
        LITELLM_AUDIO_ROUTES=list(audio_routes),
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


class TestMockModels(unittest.TestCase):
    """A mock is declared like any other model; the routing shape is the filter's."""

    def test_the_mock_is_published_although_no_provider_holds_a_key(self) -> None:
        published = routes(render(remote_models=[MOCK]))
        self.assertEqual(
            set(published),
            {MOCK["alias"]},
            "an empty model_list makes the gateway answer 400 for the chat model "
            "while every name-level variable still resolves to it",
        )
        self.assertEqual(published[MOCK["alias"]]["mock_response"], MOCK["response"])

    def test_a_response_carrying_yaml_punctuation_survives_the_render(self) -> None:
        awkward = {**MOCK, "response": 'a: b\n"c" #d'}
        published = routes(render(remote_models=[awkward]))
        self.assertEqual(published[MOCK["alias"]]["mock_response"], awkward["response"])


class TestRouterAlias(unittest.TestCase):
    """The router is one more alias, and the hook is what makes it mean anything."""

    def test_no_alias_publishes_no_router_route(self) -> None:
        self.assertNotIn("auto", routes(render(ollama=[SHARED])))

    def test_the_alias_is_published_beside_every_other_route(self) -> None:
        published = routes(render(ollama=[SHARED, OLLAMA_ONLY], router_alias="auto"))
        self.assertEqual(
            set(published), {SHARED["alias"], OLLAMA_ONLY["alias"], "auto"}
        )

    def test_the_alias_raises_rather_than_serving_a_default(self) -> None:
        published = routes(render(ollama=[SHARED, OLLAMA_ONLY], router_alias="auto"))
        self.assertEqual(
            published["auto"]["mock_response"],
            "litellm.InternalServerError",
            "the hook rewrites this alias before it is ever routed, so reaching "
            "the entry at all means the router did not run; answering from some "
            "default would hide that behind a plausible reply",
        )

    def test_the_alias_carries_no_backend_of_its_own(self) -> None:
        published = routes(render(ollama=[SHARED], router_alias="auto"))
        self.assertNotIn(
            "api_base",
            published["auto"],
            "pointing the alias at a backend is what made a broken router look "
            "like a working one",
        )

    def test_an_empty_model_list_publishes_no_router_route(self) -> None:
        self.assertEqual(render(router_alias="auto")["model_list"], [])


class TestTraits(unittest.TestCase):
    """What the hook filters on has to survive the render."""

    def test_declared_traits_reach_the_model_info(self) -> None:
        traits = {"vision": True, "tools": True, "cost_tier": 3}
        config = render(
            keys={"openrouter": "sk-or"}, remote_models=[{**BONSAI, "traits": traits}]
        )
        entry = (config.get("model_list") or [])[0]
        self.assertEqual(entry["model_info"]["traits"], traits)

    def test_a_backend_model_carries_its_traits(self) -> None:
        config = render(ollama=[{**SHARED, "traits": {"tools": True}}])
        entry = (config.get("model_list") or [])[0]
        self.assertEqual(entry["model_info"]["traits"], {"tools": True})

    def test_a_model_without_traits_publishes_none(self) -> None:
        entry = (render(ollama=[SHARED]).get("model_list") or [])[0]
        self.assertNotIn("model_info", entry)

    def test_traits_and_a_context_window_coexist(self) -> None:
        config = render(
            ollama=[{**SHARED, "context": 32768, "traits": {"tools": True}}]
        )
        info = (config.get("model_list") or [])[0]["model_info"]
        self.assertEqual(info["max_input_tokens"], 32768)
        self.assertEqual(info["traits"], {"tools": True})


class TestMeasuredSpeed(unittest.TestCase):
    """A rate has no catalogue, so the deploy measures it and renders it back."""

    def _entry(self, **kwargs):
        return (render(ollama=[SHARED], **kwargs).get("model_list") or [])[0]

    def test_a_measured_rate_becomes_a_trait(self) -> None:
        alias = self._entry()["model_name"]
        entry = self._entry(measured_speed={alias: 41.7})
        self.assertEqual(entry["model_info"]["traits"], {"speed": 41.7})

    def test_a_measured_rate_joins_the_declared_traits(self) -> None:
        config = render(
            ollama=[{**SHARED, "traits": {"tools": True}}],
            measured_speed={SHARED["alias"]: 41.7},
        )
        traits = (config.get("model_list") or [])[0]["model_info"]["traits"]
        self.assertEqual(traits, {"tools": True, "speed": 41.7})

    def test_a_declared_rate_outranks_the_measured_one(self) -> None:
        config = render(
            ollama=[{**SHARED, "traits": {"speed": 5}}],
            measured_speed={SHARED["alias"]: 41.7},
        )
        traits = (config.get("model_list") or [])[0]["model_info"]["traits"]
        self.assertEqual(
            traits,
            {"speed": 5},
            "a declaration is the operator overriding the measurement, so the "
            "measurement must not overwrite it back on the next deploy",
        )

    def test_a_rate_for_a_model_that_is_gone_publishes_nothing(self) -> None:
        entry = self._entry(measured_speed={"a-model-nobody-serves": 41.7})
        self.assertNotIn("model_info", entry)


class TestKeyPools(unittest.TestCase):
    ALIAS = "anthropic/claude-sonnet-5-5"
    KEYS = ("sk-ant-first-fixture", "sk-ant-second-fixture", "sk-ant-third-fixture")

    def _deployments(self, config):
        return [
            entry for entry in config["model_list"] if entry["model_name"] == self.ALIAS
        ]

    def test_one_key_publishes_one_deployment_and_no_router_settings(self) -> None:
        config = render(keys={"anthropic": self.KEYS[0]})
        deployments = self._deployments(config)
        self.assertEqual(len(deployments), 1)
        self.assertEqual(
            deployments[0]["litellm_params"]["api_key"],
            "os.environ/ANTHROPIC_API_KEY",
        )
        self.assertNotIn("router_settings", config)

    def test_three_keys_publish_three_deployments_under_one_alias(self) -> None:
        deployments = self._deployments(render(keys={"anthropic": self.KEYS}))
        self.assertEqual(len(deployments), 3)
        self.assertEqual(
            {entry["litellm_params"]["model"] for entry in deployments},
            {self.ALIAS},
        )
        self.assertEqual(
            [entry["litellm_params"]["api_key"] for entry in deployments],
            [
                "os.environ/ANTHROPIC_API_KEY",
                "os.environ/ANTHROPIC_API_KEY_2",
                "os.environ/ANTHROPIC_API_KEY_3",
            ],
        )

    def test_an_exhausted_key_moves_the_request_to_another_key(self) -> None:
        policies = render(keys={"anthropic": self.KEYS})["router_settings"][
            "model_group_retry_policy"
        ]
        self.assertEqual(
            set(policies),
            {m["alias"] for m in REMOTE_MODELS if m["provider"] == "anthropic"},
        )
        self.assertEqual(
            policies[self.ALIAS]["BadRequestErrorRetries"],
            2,
            "LiteLLM raises a 400 such as an exhausted credit balance at once "
            "unless the model group's retry policy names BadRequestError",
        )
        self.assertEqual(policies[self.ALIAS]["AuthenticationErrorRetries"], 2)
        self.assertEqual(policies[self.ALIAS]["RateLimitErrorRetries"], 2)

    def test_a_single_key_provider_beside_a_pool_keeps_default_retries(
        self,
    ) -> None:
        policies = render(keys={"anthropic": self.KEYS, "openai": "sk-oa-fixture"})[
            "router_settings"
        ]["model_group_retry_policy"]
        openai = [m["alias"] for m in REMOTE_MODELS if m["provider"] == "openai"]
        self.assertTrue(openai)
        for alias in openai:
            self.assertNotIn(alias, policies)

    def test_the_config_names_variables_never_key_values(self) -> None:
        rendered = json.dumps(render(keys={"anthropic": self.KEYS}))
        for key in self.KEYS:
            self.assertNotIn(key, rendered)

    def test_a_repeated_key_is_one_deployment(self) -> None:
        deployments = self._deployments(
            render(keys={"anthropic": [self.KEYS[0], self.KEYS[0]]})
        )
        self.assertEqual(len(deployments), 1)


class TestHookRegistration(unittest.TestCase):
    """The callback string and the mounted file are one name in two files."""

    def _mounted_module(self) -> str:
        volumes = load_yaml(
            PROJECT_ROOT / "roles/svc-ai-litellm" / ROLE_FILE_META_VOLUMES
        )
        target = volumes["litellm_router_hook"]["mounts"][0]["target"]
        return Path(target).stem

    def test_the_callback_names_the_file_the_role_mounts(self) -> None:
        settings = render(ollama=[SHARED], router_alias="auto")["litellm_settings"]
        self.assertEqual(
            settings["callbacks"],
            [f"{self._mounted_module()}.instance"],
            "get_instance_fn resolves the callback against the config file's "
            "directory, so renaming the mount target without the callback "
            "leaves the proxy unable to start, at the next deploy and not here",
        )

    def test_without_a_router_alias_no_callback_is_loaded(self) -> None:
        self.assertNotIn(
            "callbacks",
            render(ollama=[SHARED])["litellm_settings"],
            "a gateway that publishes no router alias must not make the hook a "
            "condition of starting its proxy",
        )


if __name__ == "__main__":
    unittest.main()
