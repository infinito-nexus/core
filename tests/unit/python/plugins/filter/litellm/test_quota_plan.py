from __future__ import annotations

import unittest
from datetime import date

from plugins.filter.litellm.key_pool import litellm_key_probes
from plugins.filter.litellm.quota_plan import (
    CATEGORIES,
    cycle_end,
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
            "day zero": ([{"expires": "*-*-00"}], 1),
            "day 32": ([{"expires": "*-*-32"}], 1),
            "single digit day": ([{"expires": "*-*-5"}], 1),
            "other calendar form": ([{"expires": "Mon *-*-*"}], 1),
            "last day offset": ([{"expires": "*-*~02"}], 1),
        }
        for name, (quotas, count) in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                plan(quotas, count, CHAIN)

    def test_the_error_names_the_accepted_forms(self):
        with self.assertRaises(ValueError) as caught:
            plan([{"expires": "monthly"}], 1, CHAIN)
        self.assertIn("*-*-DD", str(caught.exception))
        self.assertIn("*-*~01", str(caught.exception))
        self.assertIn("*-*-*", str(caught.exception))


def at(today, quotas, chain=CHAIN):  # nocheck: clean.default-value -- fixture
    return litellm_key_plan(
        {"anthropic": quotas}, {"anthropic": len(quotas)}, today, RATES, chain
    )["anthropic"]


class TestCycleEnd(unittest.TestCase):
    def test_a_day_still_ahead_ends_this_month(self):
        self.assertEqual(cycle_end("*-*-20", date(2026, 12, 16)), date(2026, 12, 20))

    def test_the_renewal_day_itself_is_the_cycle_end(self):
        self.assertEqual(cycle_end("*-*-16", date(2026, 12, 16)), date(2026, 12, 16))

    def test_a_day_already_past_ends_next_month_across_the_year(self):
        self.assertEqual(cycle_end("*-*-05", date(2026, 12, 16)), date(2027, 1, 5))

    def test_a_month_without_the_day_ends_on_its_last_day(self):
        self.assertEqual(cycle_end("*-*-31", date(2027, 2, 10)), date(2027, 2, 28))
        self.assertEqual(cycle_end("*-*-30", date(2028, 2, 1)), date(2028, 2, 29))

    def test_last_day_of_the_month(self):
        self.assertEqual(cycle_end("*-*~01", date(2027, 2, 10)), date(2027, 2, 28))
        self.assertEqual(cycle_end("*-*~01", date(2026, 12, 31)), date(2026, 12, 31))

    def test_a_daily_cycle_ends_today(self):
        self.assertEqual(cycle_end("*-*-*", date(2026, 12, 31)), date(2026, 12, 31))

    def test_an_iso_date_is_no_cycle(self):
        self.assertIsNone(cycle_end("2027-01-31", date(2026, 12, 16)))


WIZARD_BUDGET = {"amount": 200, "currency": "USD"}


class TestRecurringKeys(unittest.TestCase):
    def test_a_recurring_key_is_never_dropped(self):
        keys = at("2027-03-29", [{"expires": "*-*-05"}, {"expires": "*-*~01"}])
        self.assertEqual(sorted(key["index"] for key in keys), [0, 1])

    def test_the_cycle_ending_first_is_used_first_and_the_lead_moves(self):
        accounts = [
            {"label": "ultra-1", "expires": "*-*-20"},
            {"label": "ultra-2", "expires": "*-*-05"},
            {"label": "ultra-3", "expires": "*-*~01"},
        ]
        self.assertEqual(
            [key["index"] for key in at("2026-12-16", accounts)], [0, 2, 1]
        )
        self.assertEqual(
            [key["index"] for key in at("2026-12-21", accounts)], [2, 1, 0]
        )
        self.assertEqual(
            [key["index"] for key in at("2027-01-01", accounts)], [1, 0, 2]
        )

    def test_recurring_keys_rank_with_dated_and_undated_ones(self):
        keys = at(
            "2026-12-16",
            [{}, {"expires": "2026-12-18"}, {"expires": "*-*-17"}],
        )
        self.assertEqual([key["index"] for key in keys], [2, 1, 0])

    def test_the_wizard_entry_budgets_per_its_period(self):
        entry = {
            "label": "ultra-1",
            "expires": "*-*-07",
            "budget": WIZARD_BUDGET,
            "per": "30d",
        }
        (key,) = at("2026-12-16", [entry])
        self.assertEqual(key["max_budget"], 200.0)
        self.assertEqual(key["budget_duration"], "30d")

    def test_a_recurring_budget_without_period_renews_monthly(self):
        (key,) = at("2026-12-16", [{"expires": "*-*~01", "budget": WIZARD_BUDGET}])
        self.assertEqual(key["budget_duration"], "1mo")

    def test_a_daily_budget_renews_every_day(self):
        (key,) = at("2026-12-16", [{"renews": "*-*-*", "budget": WIZARD_BUDGET}])
        self.assertEqual(key["budget_duration"], "1d")

    def test_a_daily_key_goes_before_monthly_and_undated_ones(self):
        keys = at("2026-12-16", [{}, {"renews": "*-*-17"}, {"renews": "*-*-*"}])
        self.assertEqual([key["index"] for key in keys], [2, 1, 0])

    def test_renews_and_expires_rank_by_whichever_comes_first(self):
        keys = at(
            "2026-12-16",
            [
                {"renews": "*-*-28"},
                {"renews": "*-*-28", "expires": "2026-12-20"},
                {"renews": "*-*-18", "expires": "2027-06-30"},
            ],
        )
        self.assertEqual([key["index"] for key in keys], [2, 1, 0])

    def test_a_renewing_key_past_its_expiry_is_dropped(self):
        keys = at("2026-12-16", [{"renews": "*-*-18", "expires": "2026-12-15"}, {}])
        self.assertEqual([key["index"] for key in keys], [1])

    def test_a_renewing_key_with_an_expiry_budgets_per_cycle(self):
        entry = {"renews": "*-*-18", "expires": "2027-06-30", "budget": WIZARD_BUDGET}
        (key,) = at("2026-12-16", [entry])
        self.assertEqual(key["budget_duration"], "1mo")

    def test_a_cycle_in_expires_reads_as_renews(self):
        self.assertEqual(
            at("2026-12-16", [{"expires": "*-*-18"}, {"expires": "2026-12-30"}]),
            at("2026-12-16", [{"renews": "*-*-18"}, {"expires": "2026-12-30"}]),
        )

    def test_invalid_renewals_fail_loudly(self):
        cases = {
            "date in renews": {"renews": "2027-01-31"},
            "cycle in both": {"renews": "*-*-18", "expires": "*-*-20"},
        }
        for name, entry in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                at("2026-12-16", [entry])

    def test_a_euro_budget_on_a_recurring_key_converts(self):
        entry = {"expires": "*-*-07", "budget": {"amount": 100, "currency": "EUR"}}
        (key,) = at("2026-12-16", [{**entry, "per": "30d"}])
        self.assertEqual(key["max_budget"], 110.0)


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
