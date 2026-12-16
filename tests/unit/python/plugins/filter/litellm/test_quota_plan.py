from __future__ import annotations

import unittest

from plugins.filter.litellm.key_pool import litellm_key_probes
from plugins.filter.litellm.quota_plan import (
    CATEGORIES,
    litellm_fallbacks,
    litellm_key_plan,
)

TODAY = "2026-12-16"
RATES = {
    "currency_usd": {"USD": 1.0, "EUR": 1.1},
    "token_price_usd_per_mtok": {"anthropic": 20},
}
CHAIN = list(CATEGORIES)
PAID_FIRST = ["paid", "credit", "openrouter", "free", "local"]


def plan(quotas, count, chain):
    return litellm_key_plan(
        {"anthropic": quotas}, {"anthropic": count}, TODAY, RATES, chain
    )["anthropic"]


class TestKeyPlan(unittest.TestCase):
    def test_the_soonest_expiry_goes_first_and_keys_without_one_last(self):
        keys = plan(
            [{}, {"expires": "2027-02-28"}, {"expires": "2027-01-31"}], 3, CHAIN
        )
        self.assertEqual([key["index"] for key in keys], [2, 1, 0])
        self.assertEqual([key["order"] for key in keys], [1, 2, 3])

    def test_paid_before_credit_puts_keys_without_expiry_first(self):
        keys = plan([{"expires": "2027-01-31"}, {}], 2, PAID_FIRST)
        self.assertEqual([key["index"] for key in keys], [1, 0])

    def test_an_expired_key_is_dropped(self):
        keys = plan([{"expires": "2026-12-15"}, {}], 2, CHAIN)
        self.assertEqual([key["index"] for key in keys], [1])

    def test_a_euro_budget_becomes_usd_until_the_expiry(self):
        quota = {"expires": "2027-01-15", "budget": {"amount": 50, "currency": "EUR"}}
        (key,) = plan([quota], 1, CHAIN)
        self.assertEqual(key["max_budget"], 55.0)
        self.assertEqual(key["budget_duration"], "30d")

    def test_a_token_quota_becomes_usd_at_the_provider_price(self):
        (key,) = plan([{"tokens": 2_000_000, "per": "1mo"}], 1, CHAIN)
        self.assertEqual(key["max_budget"], 40.0)
        self.assertEqual(key["budget_duration"], "1mo")

    def test_a_key_without_quota_in_a_planned_pool_has_no_budget(self):
        keys = plan([{"expires": "2027-01-31"}, {}], 2, CHAIN)
        self.assertIsNone(keys[1]["max_budget"])
        self.assertIsNone(keys[1]["budget_duration"])

    def test_a_pool_without_quotas_keeps_every_key_unordered(self):
        self.assertEqual(plan([], 2, CHAIN), [{"index": 0}, {"index": 1}])

    def test_invalid_entries_fail_loudly(self):
        cases = {
            "more entries than keys": ([{}, {}], 1),
            "budget and tokens": (
                [{"tokens": 1, "budget": {"amount": 1, "currency": "USD"}}],
                1,
            ),
            "unknown currency": ([{"budget": {"amount": 1, "currency": "CHF"}}], 1),
            "bad date": ([{"expires": "31.01.2027"}], 1),
        }
        for name, (quotas, count) in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                plan(quotas, count, CHAIN)


GROUPS = {"openrouter": ["or/auto"], "free": ["free/auto"], "local": ["qwen"]}


class TestFallbacks(unittest.TestCase):
    def test_every_alias_falls_back_in_chain_order(self):
        self.assertEqual(
            litellm_fallbacks(["claude"], GROUPS, CHAIN),
            [{"claude": ["or/auto", "free/auto", "qwen"]}],
        )

    def test_a_reordered_chain_reorders_the_targets(self):
        chain = ["credit", "paid", "local", "free", "openrouter"]
        self.assertEqual(
            litellm_fallbacks(["claude"], GROUPS, chain),
            [{"claude": ["qwen", "free/auto", "or/auto"]}],
        )

    def test_a_chain_missing_a_category_is_refused(self):
        with self.assertRaises(ValueError):
            litellm_fallbacks(["claude"], GROUPS, ["credit", "paid"])

    def test_nothing_to_fall_back_to_yields_nothing(self):
        self.assertEqual(litellm_fallbacks(["claude"], {}, CHAIN), [])


class TestProbes(unittest.TestCase):
    def test_only_planned_keys_are_probed(self):
        probes = litellm_key_probes(
            [{"alias": "claude", "provider": "anthropic"}],
            {"anthropic": [{"index": 1, "order": 1}]},
        )
        self.assertEqual(
            [probe["key_env"] for probe in probes], ["ANTHROPIC_API_KEY_2"]
        )


if __name__ == "__main__":
    unittest.main()
