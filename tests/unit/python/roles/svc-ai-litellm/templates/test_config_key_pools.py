from __future__ import annotations

import json
import unittest

from .test_config_model_list import REMOTE_MODELS, SHARED, render

KEYS = ("sk-ant-credit-fixture", "sk-ant-paid-fixture")
PLAN = {
    "anthropic": [
        {"index": 1, "order": 1, "max_budget": 54.0, "budget_duration": "30d"},
        {"index": 0, "order": 2, "max_budget": None, "budget_duration": None},
    ]
}
SONNET = "anthropic/claude-sonnet-5-5"
LOCAL_FIRST = ["credit", "paid", "local", "openrouter", "free"]


def sonnet(config):
    return [
        entry["litellm_params"]
        for entry in config["model_list"]
        if entry["model_name"] == SONNET
    ]


def fallbacks(config):
    return {
        alias: targets
        for entry in config["router_settings"]["fallbacks"]
        for alias, targets in entry.items()
    }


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

    def test_every_pooled_deployment_names_the_variable_the_watcher_tracks(
        self,
    ) -> None:
        deployments = self._deployments(render(keys={"anthropic": self.KEYS}))
        self.assertEqual(
            [entry["model_info"]["key_env"] for entry in deployments],
            [
                entry["litellm_params"]["api_key"].removeprefix("os.environ/")
                for entry in deployments
            ],
        )

    def test_a_rejected_key_rests_at_once_while_rate_limits_keep_tolerance(
        self,
    ) -> None:
        settings = render(keys={"anthropic": self.KEYS})["router_settings"]
        policy = settings["allowed_fails_policy"]
        self.assertEqual(policy["AuthenticationErrorAllowedFails"], 0)
        self.assertNotIn("RateLimitErrorAllowedFails", policy)
        self.assertNotIn("TimeoutErrorAllowedFails", policy)
        self.assertGreater(settings["allowed_fails"], 0)

    def test_a_repeated_key_is_one_deployment(self) -> None:
        deployments = self._deployments(
            render(keys={"anthropic": [self.KEYS[0], self.KEYS[0]]})
        )
        self.assertEqual(len(deployments), 1)


class TestQuotaRouting(unittest.TestCase):
    def test_a_planned_key_carries_its_order_and_budget(self) -> None:
        params = sonnet(render(keys={"anthropic": KEYS}, key_plan=PLAN))
        self.assertEqual(
            [(p["api_key"], p["order"], p.get("max_budget")) for p in params],
            [
                ("os.environ/ANTHROPIC_API_KEY_2", 1, 54.0),
                ("os.environ/ANTHROPIC_API_KEY", 2, None),
            ],
        )

    def test_without_quotas_no_key_carries_an_order(self) -> None:
        params = sonnet(render(keys={"anthropic": KEYS}))
        self.assertEqual(len(params), 2)
        self.assertFalse(any("order" in p for p in params))

    def test_a_failed_alias_falls_back_along_the_chain(self) -> None:
        config = render(
            ollama=[SHARED],
            keys={"anthropic": KEYS[0], "openrouter": "sk-or-fixture"},
        )
        self.assertEqual(
            fallbacks(config)[SONNET], ["openrouter/auto", SHARED["alias"]]
        )
        self.assertEqual(config["router_settings"]["cooldown_time"], 300)

    def test_the_chain_can_put_local_first(self) -> None:
        config = render(
            ollama=[SHARED],
            keys={"anthropic": KEYS[0], "openrouter": "sk-or-fixture"},
            chain=LOCAL_FIRST,
        )
        self.assertEqual(
            fallbacks(config)[SONNET], [SHARED["alias"], "openrouter/auto"]
        )

    def test_nothing_to_fall_back_to_renders_no_fallbacks(self) -> None:
        config = render(keys={"anthropic": KEYS[0]})
        self.assertNotIn("router_settings", config)


if __name__ == "__main__":
    unittest.main()
