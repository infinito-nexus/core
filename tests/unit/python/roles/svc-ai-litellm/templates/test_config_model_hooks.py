from __future__ import annotations

import unittest
from pathlib import Path

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

from . import PROJECT_ROOT
from .test_config_model_list import BONSAI, MOCK, OLLAMA_ONLY, SHARED, render, routes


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

    def test_the_key_watch_loads_the_filter_the_role_mounts(self) -> None:
        volumes = load_yaml(
            PROJECT_ROOT / "roles/svc-ai-litellm" / ROLE_FILE_META_VOLUMES
        )
        module = Path(volumes["litellm_key_state_filter"]["mounts"][0]["target"]).stem
        settings = render(ollama=[SHARED], key_watch=True)["litellm_settings"]
        self.assertEqual(settings["callbacks"], [f"{module}.instance"])

    def test_without_a_router_alias_no_callback_is_loaded(self) -> None:
        self.assertNotIn(
            "callbacks",
            render(ollama=[SHARED])["litellm_settings"],
            "a gateway that publishes no router alias must not make the hook a "
            "condition of starting its proxy",
        )


if __name__ == "__main__":
    unittest.main()
