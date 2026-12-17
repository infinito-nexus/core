from __future__ import annotations

import unittest
import unittest.mock

from ansible.parsing.vault import (
    EncryptedString,
    VaultLib,
    VaultSecret,
    VaultSecretsContext,
)

from plugins.filter.litellm.key_pool import (
    litellm_key_counts,
    litellm_key_env,
    litellm_key_pools,
    litellm_key_probes,
    litellm_key_retry_policies,
    litellm_key_watch_keys,
)
from plugins.filter.litellm.model_routes import litellm_model_routes

CLAUDE = {
    "alias": "anthropic/claude-sonnet-4-5",
    "model": "anthropic/claude-sonnet-4-5",
    "provider": "anthropic",
}
ROUTED = {
    "alias": "openrouter/auto",
    "model": "openai/openrouter/auto",
    "provider": "openrouter",
    "api_base": "https://openrouter.ai/api/v1",  # nocheck: url
    "max_output_tokens": 1024,
    "traits": {"local": False},
}


def declared_routes(key_counts, declared=(CLAUDE,), ollama=()):
    return litellm_model_routes(
        list(ollama),
        [],
        list(declared),
        ollama_url="http://ollama:11434",
        lmstudio_url="http://lmstudio:1234",
        max_tokens=512,
        timeout=60,
        mock_provider="mock",
        key_plan={
            provider: [{"index": index} for index in range(count)]
            for provider, count in key_counts.items()
        },
    )


class TestKeyPools(unittest.TestCase):
    def test_the_primary_key_comes_first_and_duplicates_collapse(self) -> None:
        pools = litellm_key_pools(
            {"anthropic": "sk-a"}, {"anthropic": ["sk-b", "sk-a", " sk-c "]}
        )
        self.assertEqual(pools["anthropic"], ["sk-a", "sk-b", "sk-c"])

    def test_a_provider_without_any_key_has_an_empty_pool(self) -> None:
        self.assertEqual(
            litellm_key_pools({"openai": ""}, {"openai": []}), {"openai": []}
        )

    def test_a_provider_without_a_list_slot_keeps_its_single_key(self) -> None:
        self.assertEqual(
            litellm_key_pools({"freellmapi": "fixture"}, {}),
            {"freellmapi": ["fixture"]},
        )

    def test_a_string_in_the_list_slot_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "anthropic_api_keys"):
            litellm_key_pools({"anthropic": "sk-a"}, {"anthropic": "sk-b"})

    def test_extra_keys_without_a_primary_key_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "anthropic_api_key is empty"):
            litellm_key_pools({"anthropic": ""}, {"anthropic": ["sk-b"]})

    def test_counts_carry_no_key_value(self) -> None:
        counts = litellm_key_counts({"anthropic": ["sk-a", "sk-b"], "openai": []})
        self.assertEqual(counts, {"anthropic": 2, "openai": 0})


class TestKeyEnv(unittest.TestCase):
    def test_the_first_key_keeps_the_single_key_variable(self) -> None:
        self.assertEqual(litellm_key_env("anthropic", 0), "ANTHROPIC_API_KEY")

    def test_later_keys_are_numbered_from_two(self) -> None:
        self.assertEqual(litellm_key_env("anthropic", 2), "ANTHROPIC_API_KEY_3")


class TestPooledRoutes(unittest.TestCase):
    def test_one_key_publishes_one_route(self) -> None:
        built = declared_routes({"anthropic": 1})
        self.assertEqual(
            [route["params"]["api_key"] for route in built],
            ["os.environ/ANTHROPIC_API_KEY"],
        )

    def test_three_keys_publish_three_routes_under_one_alias(self) -> None:
        built = declared_routes({"anthropic": 3})
        self.assertEqual({route["alias"] for route in built}, {CLAUDE["alias"]})
        self.assertEqual(
            [route["params"]["api_key"] for route in built],
            [
                "os.environ/ANTHROPIC_API_KEY",
                "os.environ/ANTHROPIC_API_KEY_2",
                "os.environ/ANTHROPIC_API_KEY_3",
            ],
        )
        self.assertEqual(
            {route["params"]["model"] for route in built}, {CLAUDE["model"]}
        )


class TestProbes(unittest.TestCase):
    def test_each_model_is_probed_once_per_key(self) -> None:
        probes = litellm_key_probes(
            [CLAUDE], {"anthropic": [{"index": 0}, {"index": 1}]}
        )
        self.assertEqual(
            [probe["key_env"] for probe in probes],
            [
                "ANTHROPIC_API_KEY",
                "ANTHROPIC_API_KEY_2",
            ],
        )
        self.assertEqual({probe["alias"] for probe in probes}, {CLAUDE["alias"]})


class TestSingleKeyParamsUnchanged(unittest.TestCase):
    def test_one_key_params_keep_the_pre_pool_content_and_key_order(self) -> None:
        params = declared_routes({"openrouter": 1}, declared=(ROUTED,))[0]["params"]
        self.assertEqual(
            list(params.items()),
            [
                ("model", ROUTED["model"]),
                ("api_key", "os.environ/OPENROUTER_API_KEY"),
                ("timeout", 60),
                ("max_tokens", 1024),
                ("api_base", ROUTED["api_base"]),
            ],
            "LiteLLM derives each deployment id from its litellm_params in key "
            "order, so a reordered single-key route gets a new id",
        )


class TestRetryPolicies(unittest.TestCase):
    def test_only_aliases_of_a_pooled_provider_get_a_policy(self) -> None:
        policies = litellm_key_retry_policies(
            [CLAUDE, ROUTED], {"anthropic": 3, "openrouter": 1}
        )
        self.assertEqual(set(policies), {CLAUDE["alias"]})
        self.assertEqual(policies[CLAUDE["alias"]]["BadRequestErrorRetries"], 2)

    def test_a_content_policy_refusal_is_not_replayed_on_another_key(self) -> None:
        policy = litellm_key_retry_policies([CLAUDE], {"anthropic": 3})[CLAUDE["alias"]]
        self.assertEqual(policy["ContentPolicyViolationErrorRetries"], 0)

    def test_an_alias_served_twice_by_single_key_providers_gets_no_policy(
        self,
    ) -> None:
        twin = {**ROUTED, "alias": CLAUDE["alias"]}
        local = {"alias": CLAUDE["alias"], "name": "local-claude-twin"}
        routes = declared_routes(
            {"anthropic": 1, "openrouter": 1}, declared=(CLAUDE, twin), ollama=[local]
        )
        self.assertEqual([route["alias"] for route in routes], [CLAUDE["alias"]] * 3)
        self.assertEqual(
            litellm_key_retry_policies(
                [CLAUDE, twin], {"anthropic": 1, "openrouter": 1}
            ),
            {},
        )


class TestVaultedKeys(unittest.TestCase):
    def test_individually_vaulted_list_items_join_the_pool(self) -> None:
        secrets = [("default", VaultSecret(b"unit-test-vault-password"))]
        vaulted = EncryptedString(
            ciphertext=VaultLib(secrets).encrypt("sk-ant-vaulted").decode()
        )
        with unittest.mock.patch.object(
            VaultSecretsContext, "_current", VaultSecretsContext(secrets)
        ):
            pools = litellm_key_pools(
                {"anthropic": "sk-ant-plain"}, {"anthropic": [vaulted]}
            )
        self.assertEqual(pools["anthropic"], ["sk-ant-plain", "sk-ant-vaulted"])


class TestWatchKeys(unittest.TestCase):
    def test_each_watched_key_carries_its_variable_and_label(self):
        keys = litellm_key_watch_keys(
            {"anthropic": 2, "openai": 1, "freellmapi": 1},
            {"anthropic": [{"label": "ultra-1"}]},
            ["anthropic", "openai"],
        )
        self.assertEqual(
            [(key["env"], key["label"]) for key in keys],
            [
                (litellm_key_env("anthropic", 0), "ultra-1"),
                (litellm_key_env("anthropic", 1), "anthropic key 2"),
                (litellm_key_env("openai", 0), "openai key 1"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
