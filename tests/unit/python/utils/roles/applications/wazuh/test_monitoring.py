# covers: meta/categories.yml utils/roles/applications/wazuh/monitoring.py
from __future__ import annotations

import datetime as dt
import unittest
from typing import TYPE_CHECKING

from utils.roles.applications.wazuh.monitoring import (
    PROBE_ATTACK,
    PROBE_CVE,
    PROBE_LOGIN,
    PROBE_SHELL,
    REDIRECTS,
    WATCHER,
    contract_errors,
    open_list_errors,
    read_role,
    read_roles,
)
from utils.roles.custom import MARKER_FILE, MARKER_HEADER
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import FULL, MadeUpRoles

if TYPE_CHECKING:
    from pathlib import Path

TODAY = dt.date(2030, 6, 15)
HOST_ONLY = {
    "tier": 0,
    "log": "unit:demo.service",
    "profile": "full",
    "login_probe": False,
    "reasons": {"tier": "no probe applies", "login_probe": "no sign-in"},
}


class MonitoringCase(MadeUpRoles):
    def errors(self, role_dir: Path, today: dt.date = TODAY) -> list[str]:
        return contract_errors(read_role(role_dir), today)

    def assert_refused(self, role_dir: Path, *expected: str) -> None:
        errors = self.errors(role_dir)
        self.assertEqual(len(expected), len(errors), errors)
        for text, error in zip(expected, errors, strict=True):
            self.assertIn(text, error)
            self.assertTrue(error.startswith(f"{role_dir.name}: "), error)


class TestReading(MonitoringCase, unittest.TestCase):
    def test_a_full_contract_passes(self) -> None:
        role = self.app("web-app-demo")
        self.assertEqual([], self.errors(role))
        self.assertFalse(read_role(role).open)

    def test_the_reasons_may_be_left_out_when_nothing_is_lowered(self) -> None:
        contract = {key: value for key, value in FULL.items() if key != "reasons"}
        role = self.role("web-app-demo", contract, compose="services: {}\n")
        self.assertEqual([], self.errors(role))

    def test_every_probe_follows_its_own_fact(self) -> None:
        off = {**HOST_ONLY, "log": "none"}
        proxy = {"openresty": {"enabled": True, "shared": True}}
        cases = {
            (PROBE_ATTACK,): self.role("web-app-vhost", off, services=proxy),
            (PROBE_LOGIN,): self.role("web-app-login", {**off, "login_probe": True}),
            (PROBE_ATTACK, PROBE_LOGIN): self.role(
                "web-app-front", {**off, "log": "proxy", "login_probe": True}
            ),
            (PROBE_CVE,): self.role("web-app-image", off, entry={"image": "demo"}),
            (PROBE_SHELL, PROBE_CVE): self.role(
                "web-app-built-here", off, compose="services: {}\n"
            ),
            (): self.role("web-app-plain", off),
        }
        for probes, role in cases.items():
            with self.subTest(role=role.name):
                self.assertEqual(probes, read_role(role).probes)

    def test_half_a_switch_neither_adds_a_host_nor_drops_an_image(self) -> None:
        for half in (
            {"enabled": True, "shared": False},
            {"enabled": False, "shared": True},
        ):
            with self.subTest(half=half):
                role = self.role(
                    "svc-bkp-demo",
                    HOST_ONLY,
                    services={"openresty": half, "test": {**half, "image": "alpine"}},
                )
                self.assertEqual((PROBE_CVE,), read_role(role).probes)

    def test_what_is_switched_off_brings_no_probe(self) -> None:
        off = {"enabled": False, "shared": False}
        role = self.role(
            "svc-bkp-demo",
            HOST_ONLY,
            services={"openresty": off, "test": {**off, "image": "alpine"}},
        )
        self.assertEqual((), read_role(role).probes)

    def test_a_role_without_metadata_is_open(self) -> None:
        (self.roles_dir / "web-app-bare").mkdir()
        self.assertTrue(read_role(self.roles_dir / "web-app-bare").open)

    def test_metadata_that_cannot_be_read_is_named_not_open(self) -> None:
        cases = {
            "a list": "- demo\n",
            "a text as entry": "demo: later\n",
            "broken YAML": "demo: [\n",
            "a day that does not exist": "demo:\n  until: 2030-13-01\n",
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                self.write(f"roles/web-app-demo/{ROLE_FILE_META_SERVICES}", text)
                with self.assertRaisesRegex(ValueError, "web-app-demo"):
                    read_role(self.roles_dir / "web-app-demo")

    def test_only_web_and_svc_roles_are_read(self) -> None:
        self.app("web-app-demo")
        self.app("svc-db-demo")
        self.app("sys-svc-demo")
        self.write("roles/web-app-file", "no directory")
        self.write("roles/web-app-left/tests/__pycache__/old.pyc", "")
        self.assertEqual(
            ["svc-db-demo", "web-app-demo"],
            [role.role for role in read_roles(self.roles_dir)],
        )

    def test_a_container_is_collected_until_its_contract_says_otherwise(self) -> None:
        compose = "services: {}\n"
        cases = {
            "web-app-open": (None, compose, True),
            "web-app-stdout": (FULL, compose, True),
            "web-app-silent": ({**FULL, "log": "none"}, compose, False),
            "web-app-host": (HOST_ONLY, None, False),
            "web-app-bare": (None, None, False),
        }
        for name, (monitoring, template, collected) in cases.items():
            with self.subTest(role=name):
                role = self.role(name, monitoring, compose=template)
                self.assertIs(collected, read_role(role).collected)


class TestShape(MonitoringCase, unittest.TestCase):
    def test_a_value_outside_the_contract_is_refused(self) -> None:
        cases = {
            "tier": (3, -1, "2", True, 1.0, "high", [2]),
            "log": ("journald", "unit:", "unit:a b", "unit:a|b", "", 1, ["stdout"]),
            "profile": ("all", False),
            "login_probe": ("yes", 1),
        }
        for key, values in cases.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    self.assert_refused(
                        self.app("web-app-demo", **{key: value}), f"{key} must be"
                    )

    def test_a_missing_key_is_refused(self) -> None:
        for key in ("tier", "log", "profile", "login_probe"):
            for value in ("absent", None):
                with self.subTest(key=key, value=value):
                    contract = {**FULL, key: None}
                    if value == "absent":
                        del contract[key]
                    role = self.role("web-app-demo", contract)
                    self.assert_refused(role, f"{key} is missing")
                    self.assertFalse(read_role(role).open)

    def test_an_empty_contract_is_no_open_role(self) -> None:
        role = self.role("web-app-demo", {})
        self.assertFalse(read_role(role).open)
        self.assertEqual(4, len(self.errors(role)))

    def test_an_unknown_key_is_refused(self) -> None:
        self.assert_refused(self.app("web-app-demo", rule=1), "'rule' is unknown")

    def test_a_contract_that_is_no_mapping_is_refused(self) -> None:
        self.assert_refused(self.role("web-app-demo", 2), "must be a mapping")

    def test_malformed_reasons_are_refused(self) -> None:
        cases = {
            "reasons must be a mapping": ["later"],
            "reasons: 'owner' is unknown": {"owner": "nobody"},
            "reasons.tier must be a text": {"tier": " "},
            "reasons.until 'soon' is no YYYY-MM-DD date": {"until": "soon"},
        }
        for expected, reasons in cases.items():
            with self.subTest(expected=expected):
                self.assert_refused(self.app("web-app-demo", reasons=reasons), expected)


class TestReasons(MonitoringCase, unittest.TestCase):
    def test_each_lowering_value_needs_its_reason(self) -> None:
        cases = {
            "tier": self.role(
                "svc-opt-none",
                {
                    **HOST_ONLY,
                    "tier": "none",
                    "log": "none",
                    "reasons": {"log": "no lines", "login_probe": "no sign-in"},
                },
            ),
            "tier: 0": self.role(
                "svc-opt-zero", {**HOST_ONLY, "reasons": {"login_probe": "no sign-in"}}
            ),
            "log": self.role("svc-opt-log", {**HOST_ONLY, "log": "none"}),
            "profile": self.app("web-app-profile", profile="events"),
            "login_probe": self.app("web-app-login", login_probe=False),
        }
        for key, role in cases.items():
            with self.subTest(key=key):
                self.assert_refused(role, f"needs a reasons.{key.split(':')[0]}")

    def test_every_missing_reason_is_named_at_once(self) -> None:
        role = self.role(
            "svc-opt-demo",
            {**HOST_ONLY, "log": "none", "profile": "events", "reasons": {}},
        )
        self.assert_refused(
            role,
            "needs a reasons.tier",
            "needs a reasons.log",
            "needs a reasons.profile",
            "needs a reasons.login_probe",
        )

    def test_a_reason_that_explains_nothing_is_refused(self) -> None:
        self.assert_refused(
            self.app("web-app-demo", reasons={"profile": "sends only events"}),
            "reasons.profile is left over",
        )


class TestTier(MonitoringCase, unittest.TestCase):
    def zero(self, **until: object) -> Path:
        return self.app("web-app-demo", tier=0, reasons={"tier": "later", **until})

    def test_tier_0_needs_an_end_date_when_a_probe_applies(self) -> None:
        self.assert_refused(self.zero(), "tier: 0 needs a reasons.until")

    def test_tier_0_needs_no_end_date_when_no_probe_applies(self) -> None:
        self.assertEqual([], self.errors(self.role("svc-opt-demo", HOST_ONLY)))

    def test_the_end_date_is_held_against_the_given_day(self) -> None:
        role = self.zero(until=TODAY)
        self.assertEqual([], self.errors(role, TODAY))
        late = self.errors(role, TODAY + dt.timedelta(days=1))
        self.assertEqual(1, len(late), late)
        self.assertIn("reasons.until 2030-06-15 is in the past", late[0])

    def test_a_quoted_end_date_counts_like_a_date(self) -> None:
        self.assertEqual([], self.errors(self.zero(until="2030-06-15")))
        self.assert_refused(self.zero(until="2030-06-14"), "is in the past")

    def test_an_end_date_without_a_tier_to_raise_is_refused(self) -> None:
        reasons = {**HOST_ONLY["reasons"], "until": TODAY}
        cases = (
            self.app("web-app-demo", reasons={"until": TODAY}),
            self.role("svc-opt-demo", {**HOST_ONLY, "reasons": reasons}),
        )
        for role in cases:
            with self.subTest(role=role.name):
                self.assert_refused(role, "reasons.until is only for tier: 0")

    def test_a_tier_above_0_needs_a_probe(self) -> None:
        for tier in (1, 2):
            with self.subTest(tier=tier):
                role = self.role(
                    "svc-opt-demo",
                    {
                        **HOST_ONLY,
                        "tier": tier,
                        "reasons": {"login_probe": "no sign-in"},
                    },
                )
                self.assert_refused(role, "no probe applies, so 0 is the highest tier")

    def test_tier_none_is_refused_for_a_role_a_probe_applies_to(self) -> None:
        reasons = {"tier": "nothing runs", "log": "no", "login_probe": "no sign-in"}
        self.assert_refused(
            self.role(
                "web-app-demo",
                {**HOST_ONLY, "tier": "none", "log": "none", "reasons": reasons},
                services={"openresty": {"enabled": True, "shared": True}},
            ),
            f"tier: none, but these probes apply: {PROBE_ATTACK}",
        )

    def test_wazuh_itself_declares_tier_none_and_nothing_higher(self) -> None:
        reasons = {"tier": "it does not collect itself", "log": "see tier"}
        silent = {"log": "none", "reasons": reasons}
        self.assertEqual([], self.errors(self.app(WATCHER, tier="none", **silent)))
        for tier, lowered in {
            0: reasons,
            1: {"log": "see tier"},
            2: {"log": "see tier"},
        }.items():
            with self.subTest(tier=tier):
                self.assert_refused(
                    self.app(WATCHER, tier=tier, log="none", reasons=lowered),
                    "the role does not collect itself, so tier: none",
                )


class TestLog(MonitoringCase, unittest.TestCase):
    def test_stdout_needs_a_container(self) -> None:
        self.assert_refused(
            self.role("svc-opt-demo", {**HOST_ONLY, "log": "stdout"}),
            "the role has no container",
        )

    def test_a_container_logs_to_stdout(self) -> None:
        for log in ("proxy", "unit:demo.service"):
            with self.subTest(log=log):
                self.assert_refused(self.app("web-app-demo", log=log), "logs to stdout")

    def test_a_container_that_hides_its_lines_is_refused(self) -> None:
        self.assert_refused(
            self.app("web-app-demo", log="none", reasons={"log": "nobody reads them"}),
            "the role has a container and so writes lines",
        )

    def test_a_role_with_flavors_names_the_source_of_each(self) -> None:
        def role(flavor: str, log: object) -> Path:
            return self.role(
                "svc-storage-demo",
                {**HOST_ONLY, "log": log},
                entry={"flavor": flavor},
            )

        both = {"kernel": "unit:in-kernel.service", "user": "unit:in-user.service"}
        for flavor in both:
            with self.subTest(flavor=flavor):
                read = read_role(role(flavor, both))
                self.assertEqual([], contract_errors(read, TODAY))
                self.assertEqual(both[flavor], read.contract.log)
        self.assert_refused(role("other", both), "no source for the flavor 'other'")
        self.assert_refused(role("user", {}), "log must be")
        self.assert_refused(role("user", {"user": "journal"}), "log must be")
        self.assert_refused(
            role("user", {**both, "kernel": "stdout"}), "the role has no container"
        )

    def test_the_redirects_log_to_the_front_proxy(self) -> None:
        proxy = {
            **HOST_ONLY,
            "tier": 1,
            "log": "proxy",
            "reasons": {"login_probe": "nobody signs in to a redirect"},
        }
        self.assertEqual([], self.errors(self.role(REDIRECTS, proxy)))
        reasons = {**HOST_ONLY["reasons"], "log": "no lines"}
        for changes in (
            {"log": "none", "reasons": reasons},
            {"tier": "none", "log": "none", "reasons": reasons},
            {"log": "unit:demo.service"},
        ):
            with self.subTest(changes=changes):
                self.assert_refused(
                    self.role(REDIRECTS, {**HOST_ONLY, **changes}),
                    "the front proxy serves its redirects, so log: proxy",
                )

    def test_tier_none_has_no_lines(self) -> None:
        self.assert_refused(
            self.role("svc-opt-demo", {**HOST_ONLY, "tier": "none"}),
            "stands for a role without lines",
        )


class TestOpenList(MonitoringCase, unittest.TestCase):
    def listed(self, *names: str, registered: tuple[str, ...] = ()) -> list[str]:
        return open_list_errors(read_roles(self.roles_dir), names, registered)

    def test_an_open_role_is_named_unless_it_is_listed(self) -> None:
        self.role("web-app-demo")
        self.assertEqual(
            ["web-app-demo: meta/services.yml has no demo.monitoring.tier"],
            self.listed(),
        )
        self.assertEqual([], self.listed("web-app-demo"))

    def test_a_pulled_role_is_named_too(self) -> None:
        self.role("web-app-cst-shop")
        self.role("web-app-guest")
        self.write(
            f"roles/web-app-guest/{MARKER_FILE}",
            f"{MARKER_HEADER}\ndirectory: web-app-guest\n",
        )
        errors = self.listed()
        self.assertEqual(2, len(errors), errors)
        self.assertTrue(errors[0].startswith("web-app-cst-shop: "), errors)
        self.assertTrue(errors[1].startswith("web-app-guest: "), errors)

    def test_the_stage_of_a_role_exempts_nothing(self) -> None:
        for stage in ("planned", "pre-alpha", "deprecated", "eol"):
            self.role(f"web-app-{stage}", entry={"lifecycle": stage})
        self.assertEqual(4, len(self.listed()))

    def test_a_listed_role_with_a_tier_has_to_go(self) -> None:
        self.app("web-app-demo")
        self.assertEqual(
            ["web-app-demo: stands in the list, but declares monitoring"],
            self.listed("web-app-demo"),
        )

    def test_a_listed_role_that_is_gone_has_to_go(self) -> None:
        self.assertEqual(
            ["web-app-gone: stands in the list, but no such role exists"],
            self.listed("web-app-gone"),
        )

    def test_a_registered_role_may_be_listed_with_and_without_its_pull(self) -> None:
        name = "web-app-guest"
        self.assertEqual([], self.listed(name, registered=(name,)))
        self.role(name)
        self.assertEqual([], self.listed(name, registered=(name,)))
        self.app(name)
        self.assertEqual(
            [f"{name}: stands in the list, but declares monitoring"],
            self.listed(name, registered=(name,)),
        )

    def test_a_role_is_listed_once(self) -> None:
        self.role("web-app-demo")
        self.assertEqual(
            ["web-app-demo: stands 2 times in the list"],
            self.listed("web-app-demo", "web-app-demo"),
        )


if __name__ == "__main__":
    unittest.main()
