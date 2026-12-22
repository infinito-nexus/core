# covers: roles/svc-ai-litellm/** tests/unit/*/roles/svc-ai-litellm/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-ai-s1/files/python/infinito_decider/__init__.py roles/svc-ai-s1/files/python/infinito_decider/history.py roles/svc-ai-s1/files/python/infinito_decider/judge.py roles/svc-ai-s1/files/python/infinito_decider/sampling.py roles/svc-ai-s1/meta/services.yml
"""The router picks a model that can serve the request, or nothing at all.

The hook ships as a template because the alias it answers to has to match the
one the route builder publishes. It is rendered here the way the role renders
it into the container, then exercised as plain Python: a wrong estimate or a
missing filter does not fail the render, it dispatches a prompt to a model that
cannot hold it and fails at the backend, after the choice was already made.

The catalog is passed in rather than taken from the installed litellm, so these
cases state which facts they rely on instead of inheriting 1595 of them.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sys
import threading
import types
import unittest
import unittest.mock
from pathlib import Path
from typing import ClassVar

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

TEMPLATE = PROJECT_ROOT / "roles/svc-ai-litellm/templates/router_hook.py.j2"
ALIAS = "auto"
RAW_MODEL_NAME_KEY = "_complexity_router_return_raw_model_name"
TODAY = "2026-09-24"
S1_URL = "http://s1:8000"

SHIPPED = load_yaml(PROJECT_ROOT / "roles/svc-ai-litellm" / ROLE_FILE_META_SERVICES)[
    "litellm"
]
SHIPPED_ROUTER = SHIPPED["router"]
SHIPPED_WEIGHTS = SHIPPED_ROUTER["weights"]
SHIPPED_MIN_CHARS_PER_TOKEN = SHIPPED_ROUTER["min_chars_per_token"]
SHIPPED_STATE_CHARS = SHIPPED_ROUTER["state_chars"]
SHIPPED_SAMPLE = SHIPPED_ROUTER["sample"]

CATALOG = {
    "gpt-4o-mini": {
        "mode": "chat",
        "max_input_tokens": 128000,
        "max_output_tokens": 16384,
        "supports_vision": True,
        "supports_function_calling": True,
        "supports_tool_choice": True,
        "supports_response_schema": True,
        "supports_pdf_input": True,
        "supports_prompt_caching": True,
        "input_cost_per_token": 1.5e-07,
        "output_cost_per_token": 6e-07,
        "tpm": 4000000,
    },
    "claude-sonnet-4-5": {
        "mode": "chat",
        "max_input_tokens": 200000,
        "supports_vision": True,
        "supports_function_calling": True,
        "input_cost_per_token": 3e-06,
        "output_cost_per_token": 1.5e-05,
    },
    "ollama/llama3": {
        "mode": "chat",
        "max_input_tokens": 8192,
        "input_cost_per_token": 0.0,
        "output_cost_per_token": 0.0,
    },
    "text-embedding-3-small": {"mode": "embedding", "max_input_tokens": 8191},
    "no-system": {"mode": "chat", "supports_system_messages": False},
    "retired": {"mode": "chat", "deprecation_date": "2025-01-01"},
    "outlives-us": {"mode": "chat", "deprecation_date": "2099-01-01"},
    "prose-dated": {"mode": "chat", "deprecation_date": "date when the model dies"},
    "one-image": {"mode": "chat", "supports_vision": True, "max_images_per_prompt": 1},
}


def _stub_litellm():
    """The hook imports litellm at module scope; it is not a test dependency."""
    if "litellm" in sys.modules:
        return
    package = types.ModuleType("litellm")
    constants = types.ModuleType("litellm.constants")
    integrations = types.ModuleType("litellm.integrations")
    custom_logger = types.ModuleType("litellm.integrations.custom_logger")

    class CustomLogger:
        pass

    custom_logger.CustomLogger = CustomLogger
    constants.RETURN_RAW_MODEL_NAME_METADATA_KEY = RAW_MODEL_NAME_KEY
    package.model_cost = {}
    sys.modules["litellm"] = package
    sys.modules["litellm.constants"] = constants
    sys.modules["litellm.integrations"] = integrations
    sys.modules["litellm.integrations.custom_logger"] = custom_logger


def load(
    *,
    remote_fallback=False,
    weights=None,
    strategy="weighted",
    sample_enabled=False,
    sample_mode=None,
    sample_trigger=None,
    sample_interval=None,
    sample_width=None,
):
    """The rendered hook, imported as the container would import it."""
    _stub_litellm()
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["to_json"] = json.dumps
    env.filters["bool"] = bool
    source = env.from_string(read_text(str(TEMPLATE))).render(
        LITELLM_ROUTER_ALIAS=ALIAS,
        LITELLM_ROUTER_REMOTE_FALLBACK=remote_fallback,
        LITELLM_ROUTER_WEIGHTS=SHIPPED_WEIGHTS if weights is None else weights,
        LITELLM_ROUTER_STRATEGY=strategy,
        LITELLM_ROUTER_MIN_CHARS_PER_TOKEN=SHIPPED_MIN_CHARS_PER_TOKEN,
        LITELLM_ROUTER_STATE_CHARS=SHIPPED_STATE_CHARS,
        LITELLM_S1_URL=S1_URL,
        LITELLM_S1_MODEL="s1-latest",
        LITELLM_S1_TIMEOUT=20,
        LITELLM_ROUTER_SAMPLE_ENABLED=sample_enabled,
        LITELLM_ROUTER_SAMPLE_MODE=SHIPPED_SAMPLE["mode"]
        if sample_mode is None
        else sample_mode,
        LITELLM_ROUTER_SAMPLE_TRIGGER=SHIPPED_SAMPLE["trigger"]
        if sample_trigger is None
        else sample_trigger,
        LITELLM_ROUTER_SAMPLE_INTERVAL=SHIPPED_SAMPLE["interval"]
        if sample_interval is None
        else sample_interval,
        LITELLM_ROUTER_SAMPLE_WIDTH=SHIPPED_SAMPLE["width"]
        if sample_width is None
        else sample_width,
    )
    module = types.ModuleType("router_hook_under_test")
    module.__file__ = str(Path(TEMPLATE).with_suffix(""))
    with (
        _decider_importable(),
        unittest.mock.patch.dict(os.environ, {"LITELLM_S1_KEY": "s1-test-key"}),
    ):
        exec(compile(source, str(TEMPLATE), "exec"), module.__dict__)
    return module


@contextlib.contextmanager
def _decider_importable():
    """Put the decider package on the path the way the role stages it.

    svc-ai-s1 owns ``infinito_decider`` and the role copies it beside
    ``router_hook.py``, which is the directory LiteLLM's ``get_instance_fn``
    already resolves imports against. Here that directory is the source tree.
    """
    staged = str(PROJECT_ROOT / "roles/svc-ai-s1/files/python")
    sys.path.insert(0, staged)
    try:
        yield
    finally:
        sys.path.remove(staged)


def local(alias, *, model=None, context=None, traits=None):
    """A route served by a backend of this deployment, so it costs nothing."""
    return _route(
        alias, {"model": model or alias, "api_base": "http://backend"}, context, traits
    )


def remote(alias, *, model=None, context=None, traits=None):
    """A route served by a keyed provider."""
    params = {"model": model or alias, "api_key": "os.environ/X_API_KEY"}
    return _route(alias, params, context, traits)


def mock(alias, *, context=None, traits=None):
    """A route that answers from its own declared response."""
    params = {"model": f"openai/{alias}", "mock_response": "pong"}
    return _route(alias, params, context, traits)


def transcription(alias):
    entry = local(alias, model="openai/speech")
    entry["model_info"] = {"mode": "audio_transcription"}
    return entry


def _route(alias, params, context, traits):
    entry = {"model_name": alias, "litellm_params": params}
    info = {}
    if context:
        info["max_input_tokens"] = context
    if traits:
        info["traits"] = traits
    if info:
        entry["model_info"] = info
    return entry


class HookCase:
    def setUp(self) -> None:
        self.hook = load()
        self.need = self.hook.summarize({})

    def eligible(self, routes, need=None, catalog=None):
        return self.hook.eligible(
            routes,
            need or self.need,
            ALIAS,
            CATALOG if catalog is None else catalog,
            TODAY,
        )

    def aliases(self, routes, need=None, catalog=None):
        return [entry["model_name"] for entry in self.eligible(routes, need, catalog)]

    def decide(self, routes, need=None, **kwargs):
        need = need or self.need
        return self.hook.decide(self.eligible(routes, need), need, **kwargs)


class TestSummarize(HookCase, unittest.TestCase):
    def test_plain_text_is_counted_and_rounded_up(self) -> None:
        self.assertEqual(
            self.hook.summarize({"messages": [{"content": "abcd"}]})["input_tokens"], 2
        )

    def test_an_image_part_raises_the_vision_demand(self) -> None:
        need = self.hook.summarize(
            {"messages": [{"content": [{"type": "image_url", "image_url": {}}]}]}
        )
        self.assertTrue(need["vision"])
        self.assertEqual(need["images"], 1)

    def test_an_audio_part_raises_the_audio_demand(self) -> None:
        need = self.hook.summarize(
            {"messages": [{"content": [{"type": "input_audio", "input_audio": {}}]}]}
        )
        self.assertTrue(need["audio"])

    def test_a_file_part_raises_the_document_demand(self) -> None:
        need = self.hook.summarize(
            {"messages": [{"content": [{"type": "file", "file": {}}]}]}
        )
        self.assertTrue(need["documents"])

    def test_a_system_role_raises_the_system_demand(self) -> None:
        need = self.hook.summarize(
            {"messages": [{"role": "system", "content": "be brief"}]}
        )
        self.assertTrue(need["system"])

    def test_a_developer_role_counts_as_a_system_message(self) -> None:
        need = self.hook.summarize(
            {"messages": [{"role": "developer", "content": "x"}]}
        )
        self.assertTrue(need["system"])

    def test_a_response_format_raises_the_schema_demand(self) -> None:
        need = self.hook.summarize({"response_format": {"type": "json_schema"}})
        self.assertTrue(need["schema"])

    def test_plain_text_response_format_demands_no_schema(self) -> None:
        self.assertFalse(
            self.hook.summarize({"response_format": {"type": "text"}})["schema"]
        )

    def test_tools_raise_the_tool_demand(self) -> None:
        self.assertTrue(self.hook.summarize({"tools": [{"type": "function"}]})["tools"])

    def test_parallel_tool_calls_raise_their_own_demand(self) -> None:
        self.assertTrue(
            self.hook.summarize({"parallel_tool_calls": True})["parallel_tools"]
        )

    def test_an_empty_request_demands_nothing(self) -> None:
        need = self.hook.summarize({})
        self.assertEqual(need["input_tokens"], 0)
        self.assertFalse(
            any(
                need[key]
                for key in ("vision", "audio", "documents", "system", "tools", "schema")
            )
        )


class TestCapabilities(HookCase, unittest.TestCase):
    """What a route can do comes from the catalog unless it says otherwise."""

    def caps(self, entry):
        return self.hook.capabilities(entry, CATALOG, TODAY)

    def test_a_catalogued_model_needs_no_declaration(self) -> None:
        caps = self.caps(remote("m", model="openai/gpt-4o-mini"))
        self.assertEqual(
            (caps["context"], caps["vision"], caps["tools"], caps["input_cost"]),
            (128000, True, True, 1.5e-07),
            "the catalog ships these facts in the image, so declaring them in "
            "meta/services.yml would only duplicate them and rot",
        )

    def test_the_output_price_is_read_too(self) -> None:
        self.assertEqual(
            self.caps(remote("m", model="openai/gpt-4o-mini"))["output_cost"], 6e-07
        )

    def test_a_prefixed_key_is_tried_before_the_bare_one(self) -> None:
        self.assertEqual(
            self.caps(local("llama3", model="ollama/llama3"))["context"], 8192
        )

    def test_a_declaration_overrides_the_catalog(self) -> None:
        caps = self.caps(
            remote("m", model="openai/gpt-4o-mini", traits={"vision": False})
        )
        self.assertFalse(caps["vision"])
        self.assertEqual(caps["context"], 128000)

    def test_an_uncatalogued_local_route_is_free(self) -> None:
        caps = self.caps(local("qwen2.5:0.5b"))
        self.assertEqual((caps["input_cost"], caps["output_cost"]), (0.0, 0.0))

    def test_an_uncatalogued_keyed_route_sorts_behind_every_priced_one(self) -> None:
        self.assertGreater(self.caps(remote("openrouter/auto"))["input_cost"], 1e-05)

    def test_an_uncatalogued_route_is_still_servable(self) -> None:
        self.assertTrue(
            self.caps(local("qwen2.5:0.5b"))["servable"],
            "a local tag is in no catalog, so reading silence as a non-chat mode "
            "would drop every locally served model",
        )

    def test_an_embedding_model_is_not_servable(self) -> None:
        self.assertFalse(
            self.caps(remote("e", model="text-embedding-3-small"))["servable"]
        )

    def test_a_declared_non_chat_mode_is_not_servable(self) -> None:
        self.assertFalse(
            self.caps(transcription("whisper-1"))["servable"],
            "the speech route names a model no catalog holds, so only its own "
            "model_info.mode tells the router it answers no chat request",
        )

    def test_system_messages_are_assumed_unless_denied(self) -> None:
        self.assertTrue(self.caps(remote("m", model="claude-sonnet-4-5"))["system"])
        self.assertFalse(self.caps(remote("m", model="no-system"))["system"])

    def test_a_past_deprecation_date_marks_the_route(self) -> None:
        self.assertTrue(self.caps(remote("m", model="retired"))["deprecated"])

    def test_a_future_deprecation_date_does_not(self) -> None:
        self.assertFalse(self.caps(remote("m", model="outlives-us"))["deprecated"])

    def test_a_prose_deprecation_value_is_not_a_date(self) -> None:
        self.assertFalse(
            self.caps(remote("m", model="prose-dated"))["deprecated"],
            "the catalog ships a sample_spec stub whose date field is prose, so "
            "parsing it as a date would retire a model on documentation",
        )


class TestEligible(HookCase, unittest.TestCase):
    def test_the_router_never_picks_itself(self) -> None:
        self.assertEqual(self.aliases([local(ALIAS), local("real")]), ["real"])

    def test_a_window_smaller_than_the_prompt_is_dropped(self) -> None:
        need = {**self.need, "input_tokens": 9000}
        self.assertEqual(
            self.aliases([local("s", context=4096), local("l", context=65536)], need),
            ["l"],
        )

    def test_a_catalogued_window_is_enforced_without_a_declaration(self) -> None:
        need = {**self.need, "input_tokens": 9000}
        self.assertEqual(
            self.aliases([local("llama3", model="ollama/llama3")], need), []
        )

    def test_the_requested_output_counts_against_the_window(self) -> None:
        need = {**self.need, "input_tokens": 4000, "max_output": 500}
        self.assertEqual(self.aliases([local("s", context=4096)], need), [])

    def test_a_vision_demand_drops_a_model_without_it(self) -> None:
        need = {**self.need, "vision": True}
        self.assertEqual(
            self.aliases(
                [local("plain"), remote("v", model="openai/gpt-4o-mini")], need
            ),
            ["v"],
        )

    def test_an_audio_demand_drops_every_model_without_it(self) -> None:
        need = {**self.need, "audio": True}
        self.assertEqual(
            self.aliases([remote("v", model="openai/gpt-4o-mini")], need), []
        )

    def test_a_document_demand_needs_pdf_support(self) -> None:
        need = {**self.need, "documents": True}
        self.assertEqual(
            self.aliases(
                [
                    remote("c", model="claude-sonnet-4-5"),
                    remote("o", model="openai/gpt-4o-mini"),
                ],
                need,
            ),
            ["o"],
        )

    def test_a_schema_demand_needs_response_schema_support(self) -> None:
        need = {**self.need, "schema": True}
        self.assertEqual(
            self.aliases(
                [
                    remote("c", model="claude-sonnet-4-5"),
                    remote("o", model="openai/gpt-4o-mini"),
                ],
                need,
            ),
            ["o"],
        )

    def test_more_images_than_the_route_takes_is_dropped(self) -> None:
        need = {**self.need, "vision": True, "images": 3}
        self.assertEqual(self.aliases([remote("one", model="one-image")], need), [])

    def test_a_system_message_drops_a_route_that_denies_them(self) -> None:
        need = {**self.need, "system": True}
        self.assertEqual(self.aliases([remote("n", model="no-system")], need), [])

    def test_an_embedding_route_is_dropped_even_when_it_would_fit(self) -> None:
        self.assertEqual(
            self.aliases([remote("e", model="text-embedding-3-small")]),
            [],
            "an embedding model answers no chat request, and reaching it fails "
            "at the backend after the choice was made",
        )

    def test_a_deprecated_route_is_dropped(self) -> None:
        self.assertEqual(
            self.aliases([remote("r", model="retired"), local("ok")]), ["ok"]
        )

    def test_an_alias_published_once_per_key_is_one_candidate(self) -> None:
        pooled = [remote("pooled", model="openai/gpt-4o-mini") for _ in range(3)]
        for index, entry in enumerate(pooled):
            entry["litellm_params"]["api_key"] = f"os.environ/X_API_KEY_{index}"
        self.assertEqual(self.aliases([*pooled, local("ok")]), ["pooled", "ok"])

    def test_a_local_and_a_remote_backend_under_one_alias_both_survive(
        self,
    ) -> None:
        shared = [local("twin"), remote("twin", model="openai/gpt-4o-mini")]
        self.assertEqual(
            [entry["litellm_params"]["model"] for entry in self.eligible(shared)],
            ["twin", "openai/gpt-4o-mini"],
        )

    def test_a_transcription_route_never_answers_a_chat_request(self) -> None:
        self.assertEqual(
            self.aliases([transcription("whisper-1"), local("ok")]), ["ok"]
        )


class TestExpectedCost(HookCase, unittest.TestCase):
    """Ranking on the input price alone reads the cheaper half of the bill."""

    def test_the_output_price_enters_the_estimate(self) -> None:
        need = {**self.need, "input_tokens": 100, "max_output": 1000}
        caps = self.hook.capabilities(
            remote("m", model="openai/gpt-4o-mini"), CATALOG, TODAY
        )
        self.assertAlmostEqual(
            self.hook.expected_cost(caps, need), 100 * 1.5e-07 + 1000 * 6e-07
        )

    def test_a_request_without_max_tokens_still_prices_an_answer(self) -> None:
        caps = self.hook.capabilities(
            remote("m", model="openai/gpt-4o-mini"), CATALOG, TODAY
        )
        self.assertGreater(self.hook.expected_cost(caps, self.need), 0.0)

    def test_a_long_answer_can_invert_the_input_price_order(self) -> None:
        catalog = {
            "wordy": {
                "mode": "chat",
                "input_cost_per_token": 1e-07,
                "output_cost_per_token": 9e-06,
            },
            "terse": {
                "mode": "chat",
                "input_cost_per_token": 5e-07,
                "output_cost_per_token": 5e-07,
            },
        }
        need = {**self.need, "input_tokens": 10, "max_output": 4000}
        routes = [remote("wordy", model="wordy"), remote("terse", model="terse")]
        self.assertEqual(
            self.hook.decide(
                self.eligible(routes, need, catalog), need, strategy="weighted"
            ),
            "terse",
            "the cheaper input price belongs to the route that would bill far "
            "more once the answer is counted",
        )


class TestLocalOnly(HookCase, unittest.TestCase):
    """A prompt can carry a credential, so it stays in the cluster by default."""

    BIG: ClassVar[dict] = {"model": ALIAS, "messages": [{"content": "x" * 30000}]}
    SECRET: ClassVar[dict] = {
        "model": ALIAS,
        "messages": [{"content": "deploy with sk-abcdefghijklmnopqrstuvwxyz012345"}],
    }

    def route(self, hook, data, routes):
        import asyncio

        proxy = types.ModuleType("litellm.proxy.proxy_server")
        proxy.llm_router = types.SimpleNamespace(model_list=routes)
        sys.modules["litellm.proxy"] = types.ModuleType("litellm.proxy")
        sys.modules["litellm.proxy.proxy_server"] = proxy
        return asyncio.run(
            hook.instance.async_pre_call_hook(None, None, dict(data), "completion")
        )

    def test_a_secret_shape_is_recognised(self) -> None:
        self.assertTrue(self.hook.carries_secret(self.SECRET))

    def test_ordinary_prose_is_not(self) -> None:
        self.assertFalse(
            self.hook.carries_secret(
                {"messages": [{"content": "my password is weak"}]}
            ),
            "a pattern that matches prose teaches callers to ignore the refusal",
        )

    def test_a_secret_stays_local_when_a_local_route_can_take_it(self) -> None:
        routes = [local("home", context=99999), remote("big", context=99999)]
        self.assertEqual(self.route(self.hook, self.SECRET, routes)["model"], "home")

    def test_remote_openai_endpoint_does_not_bypass_local_only_routing(self) -> None:
        external = local(
            "openrouter/free",
            model="openai/openrouter/free",
            context=99999,
            traits={"local": False},
        )
        external["litellm_params"]["api_base"] = (
            "https://openrouter.ai/api/v1"  # nocheck: url
        )
        routes = [local("tiny", context=10), external]
        verdict = self.route(load(remote_fallback=True), self.SECRET, routes)
        self.assertIsInstance(verdict, str)
        self.assertIn("structured secret", verdict)

    def test_by_default_a_big_prompt_does_not_leave_the_cluster(self) -> None:
        routes = [local("tiny", context=10), remote("big", context=99999)]
        verdict = self.route(self.hook, self.BIG, routes)
        self.assertIsInstance(verdict, str)
        self.assertIn("router.remote_fallback", verdict)

    def test_the_switch_lets_a_big_prompt_reach_a_remote_model(self) -> None:
        hook = load(remote_fallback=True)
        routes = [local("tiny", context=10), remote("big", context=99999)]
        self.assertEqual(self.route(hook, self.BIG, routes)["model"], "big")

    def test_the_switch_does_not_unlock_a_secret(self) -> None:
        hook = load(remote_fallback=True)
        routes = [local("tiny", context=10), remote("big", context=99999)]
        verdict = self.route(hook, self.SECRET, routes)
        self.assertIsInstance(verdict, str)
        self.assertIn("structured secret", verdict)

    def test_a_transcription_route_does_not_hold_chat_on_the_cluster(self) -> None:
        routes = [transcription("whisper-1"), remote("big", context=99999)]
        verdict = self.route(
            self.hook, {"model": ALIAS, "messages": [{"content": "hello"}]}, routes
        )
        self.assertEqual(
            verdict["model"],
            "big",
            "the speech server is local but answers no chat request, so counting "
            "it as a local route refuses every request of a gateway whose only "
            "chat models are remote",
        )

    def test_a_secret_stays_local_beside_a_transcription_route(self) -> None:
        routes = [
            transcription("whisper-1"),
            local("home", context=99999),
            remote("big", context=99999),
        ]
        self.assertEqual(self.route(self.hook, self.SECRET, routes)["model"], "home")


class TestDeciderWait(HookCase, unittest.TestCase):
    """A slow decider delays 'auto' alone, within a budget sized for its cold path."""

    COLD_DECISION_SECONDS = 40

    def route(self, data, routes):
        seen = {}

        def decide(candidates, *_args, **_kwargs):
            seen["thread"] = threading.get_ident()
            return candidates[0]["model_name"]

        async def call():
            seen["loop"] = threading.get_ident()
            return await self.hook.instance.async_pre_call_hook(
                None, None, dict(data), "completion"
            )

        proxy = types.ModuleType("litellm.proxy.proxy_server")
        proxy.llm_router = types.SimpleNamespace(model_list=routes)
        sys.modules["litellm.proxy"] = types.ModuleType("litellm.proxy")
        sys.modules["litellm.proxy.proxy_server"] = proxy
        with unittest.mock.patch.object(self.hook, "decide", decide):
            verdict = asyncio.run(call())
        return verdict, seen

    def test_the_decider_is_asked_off_the_proxy_event_loop(self) -> None:
        verdict, seen = self.route(
            {"model": ALIAS, "messages": [{"content": "hi"}]},
            [local("big", context=99999)],
        )
        self.assertEqual(verdict["model"], "big")
        self.assertNotEqual(
            seen["thread"],
            seen["loop"],
            "a blocking decider call on the loop stalls every request the proxy serves",
        )

    def test_a_request_for_another_model_never_reaches_the_decider(self) -> None:
        verdict, seen = self.route({"model": "x"}, [local("x")])
        self.assertIsNone(verdict)
        self.assertNotIn("thread", seen)

    def test_the_shipped_budget_covers_a_cold_decision(self) -> None:
        self.assertGreaterEqual(
            int(SHIPPED_ROUTER["decider_timeout"]), self.COLD_DECISION_SECONDS
        )

    def test_the_old_shared_budget_would_not(self) -> None:
        shared = load_yaml(PROJECT_ROOT / "roles/svc-ai-s1" / ROLE_FILE_META_SERVICES)
        self.assertLess(
            int(shared["s1"]["request_timeout"]), self.COLD_DECISION_SECONDS
        )


class TestLoudFailure(HookCase, unittest.TestCase):
    """A router that cannot route says so; it never answers from a default."""

    def route(self, routes, data):
        import asyncio

        proxy = types.ModuleType("litellm.proxy.proxy_server")
        proxy.llm_router = types.SimpleNamespace(model_list=routes)
        sys.modules["litellm.proxy"] = types.ModuleType("litellm.proxy")
        sys.modules["litellm.proxy.proxy_server"] = proxy
        return asyncio.run(
            self.hook.instance.async_pre_call_hook(None, None, dict(data), "completion")
        )

    def test_a_request_for_another_model_is_not_touched(self) -> None:
        self.assertIsNone(self.route([local("x")], {"model": "x"}))

    def test_no_eligible_model_is_rejected_with_the_demand(self) -> None:
        verdict = self.route(
            [local("tiny", context=1)],
            {"model": ALIAS, "messages": [{"content": "x" * 9000}]},
        )
        self.assertIsInstance(verdict, str)
        self.assertIn("cannot route", verdict)

    def test_a_routable_request_is_rewritten(self) -> None:
        verdict = self.route(
            [local("big", context=99999)],
            {"model": ALIAS, "messages": [{"content": "hi"}]},
        )
        self.assertEqual(verdict["model"], "big")

    def test_a_routed_answer_keeps_the_name_of_the_route_it_came_from(self) -> None:
        verdict = self.route(
            [local("big", context=99999)],
            {
                "model": ALIAS,
                "messages": [{"content": "hi"}],
                "metadata": {"user": "u"},
            },
        )
        self.assertEqual(verdict["metadata"], {"user": "u", RAW_MODEL_NAME_KEY: True})

    def test_the_flag_stays_out_of_the_metadata_a_provider_receives(self) -> None:
        verdict = self.route(
            [local("big", context=99999)],
            {
                "model": ALIAS,
                "messages": [{"content": "hi"}],
                "metadata": {"user": "u"},
                "litellm_metadata": {},
            },
        )
        self.assertEqual(verdict["litellm_metadata"], {RAW_MODEL_NAME_KEY: True})
        self.assertEqual(verdict["metadata"], {"user": "u"})

    def test_a_rejected_request_carries_no_flag(self) -> None:
        data = {"model": ALIAS, "messages": [{"content": "x" * 9000}], "metadata": {}}
        self.route([local("tiny", context=1)], data)
        self.assertNotIn(RAW_MODEL_NAME_KEY, data["metadata"])


class TestConventionalStrategy(HookCase, unittest.TestCase):
    def test_the_cheapest_price_wins(self) -> None:
        routes = [
            remote("pricey", model="claude-sonnet-4-5"),
            remote("cheap", model="openai/gpt-4o-mini"),
        ]
        self.assertEqual(self.decide(routes), "cheap")

    def test_a_local_model_beats_every_paid_one(self) -> None:
        self.assertEqual(
            self.decide([remote("paid", model="openai/gpt-4o-mini"), local("home")]),
            "home",
        )

    def test_a_local_model_wins_even_when_a_remote_one_is_cheaper(self) -> None:
        routes = [
            remote("free-tier", traits={"input_cost": 0.0, "output_cost": 0.0}),
            local("home", traits={"input_cost": 9.9, "output_cost": 9.9}),
        ]
        self.assertEqual(
            self.decide(routes),
            "home",
            "a prompt can carry a credential, so locality outranks price",
        )

    def test_a_mock_counts_as_local(self) -> None:
        self.assertEqual(
            self.decide([remote("paid", model="openai/gpt-4o-mini"), mock("mock/x")]),
            "mock/x",
        )

    def test_among_equal_cost_the_faster_declared_route_wins(self) -> None:
        self.assertEqual(
            self.decide(
                [
                    local("slow", traits={"speed": 12}),
                    local("fast", traits={"speed": 90}),
                ]
            ),
            "fast",
        )

    def test_a_tie_is_broken_by_alias_so_a_rerun_repeats(self) -> None:
        routes = [local("b"), local("a")]
        first = self.decide(routes)
        second = self.decide(list(reversed(routes)))
        self.assertEqual((first, second), ("a", "a"))

    def test_a_caching_route_outranks_an_equal_one_without(self) -> None:
        routes = [
            remote(
                "plain",
                model="claude-sonnet-4-5",
                traits={"input_cost": 0.0, "output_cost": 0.0},
            ),
            remote(
                "cached",
                model="openai/gpt-4o-mini",
                traits={"input_cost": 0.0, "output_cost": 0.0},
            ),
        ]
        self.assertEqual(self.decide(routes), "cached")

    def test_the_prompt_does_not_change_the_weighted_order(self) -> None:
        routes = [
            local("small", context=8192, traits={"speed": 5}),
            local("big", context=99999, traits={"speed": 90}),
        ]
        small = self.decide(routes, {**self.need, "input_tokens": 10})
        large = self.decide(routes, {**self.need, "input_tokens": 4000})
        self.assertEqual((small, large), ("big", "big"))


class DeciderStub:
    """Stands in for the System One server, recording what the router asked it.

    Args:
        choice: the alias it answers with, or None to raise a transport error.
        confidence: the confidence it reports alongside the choice.
    """

    def __init__(self, choice, confidence=0.9, question="route") -> None:
        self.choice = choice
        self.confidence = confidence
        self.question = question
        self.seen: dict = {}

    def urlopen(self, request, timeout=None):
        if self.choice is None:
            raise OSError("connection refused")
        self.seen = {
            "url": request.full_url,
            "timeout": timeout,
            "headers": {k.lower(): v for k, v in request.header_items()},
            "body": json.loads(request.data.decode()),
        }
        body = {
            "model": "gliformer-large-v1",
            "answers": {
                self.question: {
                    "type": "choice",
                    "choice": self.choice,
                    "confidence": self.confidence,
                    "probabilities": {self.choice: self.confidence},
                }
            },
            "usage": {"input_tokens": 12, "output_tokens": 1},
        }
        return _Response(json.dumps(body).encode())


class _Response:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False

    def read(self) -> bytes:
        return self.body


class TestSystemOneStrategy(HookCase, unittest.TestCase):
    """The prompt goes to the decider, which answers one typed choice."""

    ROUTES: ClassVar[list] = [
        local("small", context=4096),
        local("large", context=131072),
    ]

    def ask(self, stub, routes=None, need=None, text="pick one"):
        need = need or self.need
        with unittest.mock.patch("urllib.request.urlopen", stub.urlopen):
            return self.hook.decide(
                self.eligible(routes or self.ROUTES, need),
                need,
                text,
                strategy="system_one",
            )

    def test_the_alias_the_decider_chooses_is_the_one_routed_to(self) -> None:
        self.assertEqual(self.ask(DeciderStub("large")), "large")
        self.assertEqual(self.ask(DeciderStub("small")), "small")

    def test_the_candidates_become_the_choice_options(self) -> None:
        stub = DeciderStub("small")
        self.ask(stub)
        question = stub.seen["body"]["questions"]["route"]
        self.assertEqual(question["type"], "choice")
        self.assertEqual(sorted(question["criteria"]), ["large", "small"])

    def test_the_prompt_is_the_state_it_classifies(self) -> None:
        stub = DeciderStub("small")
        self.ask(stub, text="summarise this invoice")
        self.assertEqual(stub.seen["body"]["state"], "summarise this invoice")

    def test_the_request_carries_the_model_alias_and_the_bearer_key(self) -> None:
        stub = DeciderStub("small")
        self.ask(stub)
        self.assertEqual(stub.seen["body"]["model"], "s1-latest")
        self.assertEqual(stub.seen["headers"]["authorization"], "Bearer s1-test-key")
        self.assertEqual(stub.seen["url"], f"{S1_URL}/v1/systemone")

    def test_a_long_prompt_is_truncated_to_what_the_server_accepts(self) -> None:
        stub = DeciderStub("small")
        self.ask(stub, text="x" * 50000)
        self.assertEqual(
            len(stub.seen["body"]["state"]),
            self.hook.S1_MAX_STATE_CHARS,
            "the server answers 422 above its state limit, which would read as "
            "a routing failure rather than an oversized prompt",
        )

    def test_an_option_the_router_never_offered_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            self.ask(DeciderStub("a-model-nobody-serves"))

    def test_the_prompt_changes_the_choice_where_weights_cannot(self) -> None:
        need = {**self.need, "input_tokens": 10}
        self.assertEqual(
            self.hook.decide(
                self.eligible(self.ROUTES, need), need, strategy="weighted"
            ),
            "large",
        )
        self.assertEqual(self.ask(DeciderStub("small"), need=need), "small")

    def test_the_render_carries_the_strategy(self) -> None:
        self.assertEqual(load(strategy="system_one").ROUTER_STRATEGY, "system_one")

    def test_an_unreachable_decider_rejects_rather_than_substituting_one(self) -> None:
        hook = load(strategy="system_one")
        stub = DeciderStub(None)
        with unittest.mock.patch("urllib.request.urlopen", stub.urlopen):
            verdict = TestLoudFailure.route(
                types.SimpleNamespace(hook=hook),
                [local("small", context=4096), local("large", context=131072)],
                {"model": ALIAS, "messages": [{"content": "hi"}]},
            )
        self.assertIsInstance(
            verdict,
            str,
            "falling back to another decider would make the alias mean "
            "something the caller did not ask for",
        )
        self.assertIn("could not reach a decision", verdict)


class TestShippedConfiguration(HookCase, unittest.TestCase):
    SPEED_ONLY: ClassVar[dict] = {"locality": 0.0, "cost": 0.0, "speed": 1.0}

    def test_the_render_carries_the_shipped_weights(self) -> None:
        self.assertEqual(self.hook.ROUTER_WEIGHTS, SHIPPED_WEIGHTS)

    def test_the_shipped_strategy_reads_the_decider_service_flag(self) -> None:
        asked: list[tuple] = []
        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        env.filters["bool"] = bool
        env.from_string(SHIPPED_ROUTER["strategy"]).render(
            lookup=lambda *terms: asked.append(terms) or True
        )
        self.assertEqual(
            asked,
            [("config", "svc-ai-litellm", "services.s1.enabled")],
            "the strategy follows whether the System One service is deployed, "
            "and it reads that from the one flag that decides it",
        )

    def test_both_strategy_names_are_reachable_from_the_expression(self) -> None:
        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        env.filters["bool"] = bool
        template = env.from_string(SHIPPED_ROUTER["strategy"])
        self.assertEqual(template.render(lookup=lambda *_args: True), "system_one")
        self.assertEqual(
            template.render(lookup=lambda *_args: False),
            "weighted",
            "without the System One service there is nothing to ask, so the "
            "gateway must fall to the strategy it can compute itself",
        )

    def test_a_zero_weight_removes_the_factor(self) -> None:
        routes = [
            remote("pricey", model="claude-sonnet-4-5", traits={"speed": 99}),
            remote("cheap", model="openai/gpt-4o-mini", traits={"speed": 1}),
        ]
        self.assertEqual(self.decide(routes, weights={"cost": 1.0}), "cheap")
        self.assertEqual(self.decide(routes, weights=self.SPEED_ONLY), "pricey")

    def test_no_weighting_sends_a_secret_out_of_the_cluster(self) -> None:
        hook = load(remote_fallback=True, weights=self.SPEED_ONLY)
        routes = [
            local("home", context=99999, traits={"speed": 1}),
            remote("quick", context=99999, traits={"speed": 999}),
        ]
        verdict = TestLocalOnly.route(self, hook, TestLocalOnly.SECRET, routes)
        self.assertEqual(
            verdict["model"],
            "home",
            "the locality filter runs before the score, so a weight cannot buy "
            "a credential a trip to a provider",
        )


class TestRequestClass(unittest.TestCase):
    """History only helps when comparable requests land in the same class."""

    def setUp(self) -> None:
        self.hook = load()

    def sign(self, tokens, **flags):
        need = dict.fromkeys(("vision", "tools", "schema", "audio", "documents"), False)
        need.update(flags)
        need["input_tokens"] = tokens
        need["max_output"] = 0
        return self.hook.signature(need)

    def test_two_sizes_in_one_band_share_a_class(self) -> None:
        self.assertEqual(self.sign(300), self.sign(1000))

    def test_crossing_a_band_splits_the_class(self) -> None:
        self.assertNotEqual(self.sign(1000), self.sign(1100))

    def test_a_capability_demand_splits_the_class(self) -> None:
        self.assertNotEqual(self.sign(300), self.sign(300, vision=True))

    def test_the_largest_band_still_names_a_class(self) -> None:
        self.assertTrue(self.sign(10**9).endswith(":plain"))


class TestSampler(unittest.TestCase):
    """Comparisons cost a multiple of a request, so the trigger must hold."""

    def setUp(self) -> None:
        self.hook = load()

    def test_seconds_fires_once_and_then_waits(self) -> None:
        now = [1000.0]
        sampler = self.hook.Sampler("seconds", 900, clock=lambda: now[0])
        self.assertTrue(sampler.due())
        now[0] += 899
        self.assertFalse(sampler.due())
        now[0] += 2
        self.assertTrue(sampler.due())

    def test_requests_counts_out_the_interval(self) -> None:
        sampler = self.hook.Sampler("requests", 3)
        self.assertEqual(
            [sampler.due() for _ in range(6)],
            [False, False, True, False, False, True],
        )

    def test_probability_draws_one_in_the_interval(self) -> None:
        draws = iter([0.0, 0.5])
        sampler = self.hook.Sampler("probability", 4, draw=lambda: next(draws))
        self.assertTrue(sampler.due())
        self.assertFalse(sampler.due())


class TestDescribedMetrics(unittest.TestCase):
    """What the decider is told about a route, and what it is not told."""

    def setUp(self) -> None:
        self.hook = load()

    def describe(self, route, tally=None):
        need = self.hook.summarize({"messages": [{"role": "user", "content": "hi"}]})
        entry = self.hook.eligible([route], need, ALIAS, CATALOG, TODAY)[0]
        return self.hook.describe(entry, need, tally)

    def test_a_measured_rate_is_offered(self) -> None:
        line = self.describe(local("home", context=9999, traits={"speed": 42.5}))
        self.assertIn("42.5 tokens per second measured", line)

    def test_an_unmeasured_rate_is_left_out_rather_than_zeroed(self) -> None:
        line = self.describe(local("home", context=9999))
        self.assertNotIn("tokens per second", line)

    def test_the_price_of_this_request_is_offered(self) -> None:
        self.assertIn("costs about", self.describe(local("home", context=9999)))

    def test_an_earlier_verdict_is_offered(self) -> None:
        line = self.describe(local("home", context=9999), {"home": (7, 9)})
        self.assertIn("won 7 of 9 comparisons like this", line)

    def test_a_route_without_a_record_claims_none(self) -> None:
        line = self.describe(local("home", context=9999), {"other": (3, 3)})
        self.assertNotIn("comparisons", line)


class TestAnswerVerdict(unittest.TestCase):
    """Judging the replies, not the promises the catalog made about them."""

    def setUp(self) -> None:
        self.hook = load()

    def test_the_aliases_are_hidden_from_the_decider(self) -> None:
        stub = DeciderStub("option-0", question="verdict")
        with unittest.mock.patch("urllib.request.urlopen", stub.urlopen):
            self.hook.judge_answers("q", {"cheap": "a", "pricey": "b"})
        criteria = stub.seen["body"]["questions"]["verdict"]["criteria"]
        self.assertEqual(sorted(criteria), ["option-0", "option-1"])
        self.assertEqual(sorted(criteria.values()), ["a", "b"])

    def test_the_label_maps_back_to_the_alias_that_wrote_it(self) -> None:
        stub = DeciderStub("option-1", question="verdict")
        with unittest.mock.patch("urllib.request.urlopen", stub.urlopen):
            winner = self.hook.judge_answers("q", {"cheap": "a", "pricey": "b"})
        self.assertEqual(winner, "pricey")

    def test_an_answer_outside_the_options_is_not_read_as_a_verdict(self) -> None:
        stub = DeciderStub("option-9", question="verdict")
        with (
            unittest.mock.patch("urllib.request.urlopen", stub.urlopen),
            self.assertRaises(ValueError),
        ):
            self.hook.judge_answers("q", {"cheap": "a", "pricey": "b"})


class TestCollect(unittest.IsolatedAsyncioTestCase):
    """A route that cannot answer is absent from the comparison, not a loser."""

    def setUp(self) -> None:
        self.hook = load()

    class _Router:
        def __init__(self, replies):
            self.replies = replies

        async def acompletion(self, **kwargs):
            reply = self.replies[kwargs["model"]]
            if isinstance(reply, Exception):
                raise reply
            return types.SimpleNamespace(
                choices=[
                    types.SimpleNamespace(message=types.SimpleNamespace(content=reply))
                ]
            )

    async def test_a_raising_route_is_left_out(self) -> None:
        router = self._Router({"a": "alpha", "b": RuntimeError("upstream down")})
        replies = await self.hook.collect(
            router,
            {"messages": []},
            [{"model_name": "a"}, {"model_name": "b"}],
            2,
        )
        self.assertEqual(replies, {"a": "alpha"})

    async def test_the_width_bounds_the_fan_out(self) -> None:
        router = self._Router({"a": "alpha", "b": "beta", "c": "gamma"})
        replies = await self.hook.collect(
            router,
            {"messages": []},
            [{"model_name": "a"}, {"model_name": "b"}, {"model_name": "c"}],
            2,
        )
        self.assertEqual(sorted(replies), ["a", "b"])

    async def test_an_empty_reply_is_not_offered_for_judging(self) -> None:
        router = self._Router({"a": "", "b": "beta"})
        replies = await self.hook.collect(
            router,
            {"messages": []},
            [{"model_name": "a"}, {"model_name": "b"}],
            2,
        )
        self.assertEqual(replies, {"b": "beta"})


if __name__ == "__main__":
    unittest.main()
