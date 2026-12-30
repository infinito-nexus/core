# covers: plugins/filter/litellm/model_routes.py
from __future__ import annotations

import unittest

from ansible._internal._datatag._tags import Origin

from plugins.filter.litellm.model_routes import litellm_model_routes

OLLAMA_URL = "http://ollama:11434"
LMSTUDIO_URL = "http://lmstudio:1234"

SHARED = {"alias": "qwen2.5:0.5b", "name": "qwen2.5-0.5b-instruct", "context": 32768}
LMSTUDIO_ONLY = {"alias": "mistral:latest", "name": "mistral-7b-instruct-v0.3"}
REMOTE = {
    "alias": "openrouter/auto",
    "model": "openrouter/openrouter/auto",
    "provider": "openrouter",
}
MOCK = {
    "alias": "mock/deterministic",
    "provider": "mock",
    "response": "pong",
    "context": 131072,
}


def routes(ollama=(), lmstudio=(), declared=(), ollama_context=None):
    return litellm_model_routes(
        list(ollama),
        list(lmstudio),
        list(declared),
        ollama_url=OLLAMA_URL,
        lmstudio_url=LMSTUDIO_URL,
        max_tokens=512,
        timeout=60,
        mock_provider=MOCK["provider"],
        ollama_context=ollama_context,
    )


def by_alias(built):
    return {route["alias"]: route for route in built}


class TestPublicationOrder(unittest.TestCase):
    """The first route is what LITELLM_CHAT_MODEL names, so order is a contract."""

    def test_a_local_model_outranks_a_declared_one(self) -> None:
        built = routes(ollama=[SHARED], declared=[MOCK, REMOTE])
        self.assertEqual(next(route["alias"] for route in built), SHARED["alias"])

    def test_declared_models_keep_their_declaration_order(self) -> None:
        built = routes(declared=[MOCK, REMOTE])
        self.assertEqual(
            [route["alias"] for route in built], [MOCK["alias"], REMOTE["alias"]]
        )

    def test_nothing_declared_publishes_nothing(self) -> None:
        self.assertEqual(routes(), [])


class TestLocalBackends(unittest.TestCase):
    def test_ollama_is_called_through_its_own_scheme(self) -> None:
        params = by_alias(routes(ollama=[SHARED]))[SHARED["alias"]]["params"]
        self.assertEqual(params["model"], f"ollama/{SHARED['alias']}")
        self.assertEqual(params["api_base"], OLLAMA_URL)

    def test_a_declared_window_reaches_the_backend_and_the_model_info(self) -> None:
        route = by_alias(routes(ollama=[SHARED]))[SHARED["alias"]]
        self.assertEqual(route["params"]["num_ctx"], SHARED["context"])
        self.assertEqual(route["context"], SHARED["context"])

    def test_a_model_without_a_window_sets_no_num_ctx(self) -> None:
        route = by_alias(routes(lmstudio=[LMSTUDIO_ONLY]))[LMSTUDIO_ONLY["alias"]]
        self.assertNotIn("num_ctx", route["params"])
        self.assertIsNone(route["context"])

    def test_an_undeclared_ollama_window_is_sent_and_published(self) -> None:
        undeclared = {"alias": "lfm3:1.7b"}
        route = by_alias(routes(ollama=[undeclared], ollama_context=4096))["lfm3:1.7b"]
        self.assertEqual(route["params"]["num_ctx"], 4096)
        self.assertEqual(route["context"], 4096)

    def test_a_declared_window_outranks_the_shared_one(self) -> None:
        route = by_alias(routes(ollama=[SHARED], ollama_context=4096))[SHARED["alias"]]
        self.assertEqual(route["context"], SHARED["context"])

    def test_the_shared_window_is_not_claimed_for_lmstudio(self) -> None:
        route = by_alias(routes(lmstudio=[LMSTUDIO_ONLY], ollama_context=4096))[
            LMSTUDIO_ONLY["alias"]
        ]
        self.assertIsNone(
            route["context"],
            "LM Studio never receives the window, so publishing one would be a guess",
        )

    def test_only_local_routes_are_tried_once(self) -> None:
        built = by_alias(
            routes(ollama=[SHARED], lmstudio=[LMSTUDIO_ONLY], declared=[REMOTE])
        )
        for alias in (SHARED["alias"], LMSTUDIO_ONLY["alias"]):
            with self.subTest(alias=alias):
                self.assertEqual(built[alias]["params"]["num_retries"], 0)
        self.assertNotIn("num_retries", built[REMOTE["alias"]]["params"])

    def test_lmstudio_publishes_the_window_it_declares(self) -> None:
        route = by_alias(routes(lmstudio=[SHARED]))[SHARED["alias"]]
        self.assertEqual(
            route["context"],
            SHARED["context"],
            "the LM Studio branch used to drop the window its README promised",
        )

    def test_an_alias_both_backends_serve_is_published_once_by_ollama(self) -> None:
        built = routes(ollama=[SHARED], lmstudio=[SHARED, LMSTUDIO_ONLY])
        self.assertEqual(
            [route["alias"] for route in built],
            [SHARED["alias"], LMSTUDIO_ONLY["alias"]],
        )
        self.assertEqual(
            by_alias(built)[SHARED["alias"]]["params"]["api_base"], OLLAMA_URL
        )


class TestDeclaredModels(unittest.TestCase):
    def test_a_provider_route_reads_its_key_from_the_environment(self) -> None:
        params = by_alias(routes(declared=[REMOTE]))[REMOTE["alias"]]["params"]
        self.assertEqual(params["api_key"], "os.environ/OPENROUTER_API_KEY")
        self.assertEqual(params["model"], REMOTE["model"])

    def test_a_remote_route_without_its_own_bound_leaves_the_client_limit(
        self,
    ) -> None:
        params = by_alias(routes(declared=[REMOTE]))[REMOTE["alias"]]["params"]
        self.assertNotIn("max_tokens", params)

    def test_local_and_mock_routes_keep_the_shared_output_bound(self) -> None:
        built = by_alias(
            routes(ollama=[SHARED], lmstudio=[LMSTUDIO_ONLY], declared=[MOCK])
        )
        for alias in (SHARED["alias"], LMSTUDIO_ONLY["alias"], MOCK["alias"]):
            with self.subTest(alias=alias):
                self.assertEqual(built[alias]["params"]["max_tokens"], 512)

    def test_a_remote_route_may_declare_its_own_output_bound(self) -> None:
        declared = dict(REMOTE, max_output_tokens=64000)
        params = by_alias(routes(declared=[declared]))[REMOTE["alias"]]["params"]
        self.assertEqual(params["max_tokens"], 64000)

    def test_an_inventory_bound_as_ansible_tags_it_is_accepted_as_a_plain_int(
        self,
    ) -> None:
        tagged = Origin(path="/inventory.yml").tag(4096)
        declared = dict(REMOTE, max_output_tokens=tagged)
        params = by_alias(routes(declared=[declared]))[REMOTE["alias"]]["params"]
        self.assertIs(type(params["max_tokens"]), int)
        self.assertEqual(params["max_tokens"], 4096)

    def test_an_invalid_output_bound_aborts_instead_of_falling_back(self) -> None:
        for bound in (0, -1, None, "64000", True, 1.5):
            with self.subTest(bound=bound), self.assertRaises(ValueError):
                routes(declared=[dict(REMOTE, max_output_tokens=bound)])

    def test_a_mock_answers_from_its_own_response(self) -> None:
        params = by_alias(routes(declared=[MOCK]))[MOCK["alias"]]["params"]
        self.assertEqual(params["mock_response"], MOCK["response"])

    def test_a_mock_names_no_upstream_to_call(self) -> None:
        params = by_alias(routes(declared=[MOCK]))[MOCK["alias"]]["params"]
        self.assertNotIn("api_base", params)
        self.assertNotIn(
            "timeout", params, "a mock cannot time out against a backend it never calls"
        )

    def test_a_mock_publishes_its_window(self) -> None:
        self.assertEqual(
            by_alias(routes(declared=[MOCK]))[MOCK["alias"]]["context"], MOCK["context"]
        )


if __name__ == "__main__":
    unittest.main()
