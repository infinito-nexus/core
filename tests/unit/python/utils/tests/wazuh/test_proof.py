# covers: utils/tests/wazuh/proof.py utils/tests/wazuh/plan.py
from __future__ import annotations

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from utils.cache.yaml import dump_yaml
from utils.roles.applications.wazuh.content import FOLDER
from utils.roles.applications.wazuh.monitoring import WATCHER, read_role, read_roles
from utils.roles.lifecycle import tested_lifecycles
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.meta_lookup import get_role_lifecycle
from utils.tests.wazuh import PROBE_REQUEST, PROBES
from utils.tests.wazuh.manager import ROLES_DIR
from utils.tests.wazuh.plan import APPS_PER_NIGHT, FIXED, plan
from utils.tests.wazuh.proof import (
    AGAIN,
    OLDEST,
    merged,
    next_apps,
    overdue,
    proven_tier,
    table,
)

GIT = "web-app-gitea"
PROOF = {"date": "2026-12-29", "job": "https://ci.example/job/1"}
MONTHS = timedelta(days=60)


def ledger(**more: dict) -> dict:
    return {"probes": {}, "live": {}, "tried": {}, **more}


class TestTheProvenTier(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles = Path(tmp.name)
        self.all = dict.fromkeys(PROBES, PROOF)

    def role(self, name: str = "web-app-chat", stage: str = "beta", **more: object):
        contract = {"tier": 1, "log": "stdout", "profile": "full", "login_probe": True}
        monitoring = {**contract, **more}
        services = {
            name.rpartition("-")[2]: {
                "image": "example/chat",
                "version": "1",
                "lifecycle": stage,
                "monitoring": monitoring,
            }
        }
        path = self.roles / name / ROLE_FILE_META_SERVICES
        path.parent.mkdir(parents=True, exist_ok=True)
        dump_yaml(path, services)
        return read_role(self.roles / name)

    def tier(self, role: object, *without: str) -> str:
        proofs = {probe: PROOF for probe in PROBES if probe not in without}
        return proven_tier(role, proofs, self.roles)

    def test_a_tier_needs_every_probe_of_the_role(self) -> None:
        role = self.role()
        self.assertEqual("1", self.tier(role))
        for probe in role.probes:
            with self.subTest(probe=probe):
                self.assertEqual("0", self.tier(role, probe))
        self.assertEqual("not proven", self.tier(role, PROBE_REQUEST))

    def test_tier_2_needs_rules_of_its_own(self) -> None:
        role = self.role(tier=2)
        self.assertEqual("1", self.tier(role))
        (self.roles / role.role / FOLDER / "rules").mkdir(parents=True)
        self.assertEqual("2", self.tier(role))

    def test_a_role_ci_does_not_deploy_keeps_its_target_and_is_not_proven(self) -> None:
        roles = [
            self.role(),
            self.role("web-app-old", "eol"),
            self.role(
                WATCHER, tier="none", log="none", reasons={"tier": "a", "log": "b"}
            ),
        ]
        live = {"web-app-chat": {**PROOF, "finding": "an attack"}}
        proofs = dict.fromkeys(("web-app-chat", "web-app-old"), self.all)
        shown = table(roles, ledger(probes=proofs, live=live), {"beta"}, self.roles)
        chat, old, watcher = (
            [cell.strip() for cell in row.split("|")[1:-1]]
            for row in shown.splitlines()[2:]
        )
        self.assertEqual(["`web-app-chat`", "beta", "1", "1", ""], chat[:5])
        self.assertIn("an attack", chat[5])
        self.assertIn(PROOF["job"], chat[6])
        self.assertEqual(["eol", "1", "not proven"], old[1:4])
        self.assertIn(PROBE_REQUEST, old[4])
        self.assertEqual("", old[6])
        self.assertEqual(["none", "none", ""], watcher[2:5])

    def test_a_proof_stays_until_a_newer_one_comes(self) -> None:
        newer = {**PROOF, "date": "2027-01-01"}
        both = merged(
            ledger(probes={GIT: self.all}, tried={GIT: "2026-12-29"}),
            ledger(probes={GIT: {PROBE_REQUEST: newer}}, live={GIT: newer}),
        )
        self.assertEqual({**self.all, PROBE_REQUEST: newer}, both["probes"][GIT])
        self.assertEqual({GIT: newer}, both["live"])
        self.assertEqual({GIT: "2026-12-29"}, both["tried"])
        self.assertEqual(both, merged(both, ledger()))
        self.assertEqual(ledger(), merged({}, ledger()))


class TestTheRotation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.roles = read_roles(ROLES_DIR)
        cls.tokens = [
            f"{role.role}#{variant}"
            for role in cls.roles
            if get_role_lifecycle(ROLES_DIR / role.role) in tested_lifecycles()
            for variant in (0, 1)
        ]

    def test_every_application_is_seen_live_within_two_months(self) -> None:
        held, today, last = ledger(), date(2027, 1, 1), {}
        seen: set[str] = set()
        while today < date(2027, 1, 1) + 2 * MONTHS:
            rows, turn = plan(self.tokens, self.roles, held, today)
            self.assertEqual(len(FIXED) + APPS_PER_NIGHT, len(rows))
            for app in turn:
                self.assertLessEqual(today - last.get(app, date(2027, 1, 1)), MONTHS)
                last[app] = today
            seen |= set(turn)
            if today == date(2027, 1, 1) + MONTHS:
                first = set(seen)
            tried = dict.fromkeys(turn, today.isoformat())
            live = {app: {**PROOF, "date": day} for app, day in tried.items()}
            held = merged(held, ledger(tried=tried, live=live))
            self.assertEqual({}, overdue(held, today))
            today += timedelta(days=1)
        self.assertEqual(first, seen)
        self.assertIn(GIT, seen)

    def test_each_row_deploys_one_variant_beside_wazuh(self) -> None:
        rows, turn = plan(self.tokens, self.roles, ledger(), date(2027, 1, 1))
        fixed = {row["whitelist"].partition("#")[0] for row in FIXED}
        self.assertFalse(fixed & set(turn))
        for row, app in zip(rows[len(FIXED) :], turn, strict=True):
            self.assertEqual(
                {"whitelist": f"{app}#0", "modes": "compose", "beside": WATCHER}, row
            )

    def test_the_longest_wait_is_first_and_a_failed_try_was_a_try(self) -> None:
        names = (GIT, "web-app-nextcloud", "web-app-matomo")
        tried = {GIT: "2026-12-02", "web-app-matomo": "2026-12-01"}
        today = date(2026, 12, 3)
        found = next_apps(names, self.roles, ledger(tried=tried), 2, today)
        self.assertEqual(["web-app-nextcloud", "web-app-matomo"], found)

    def test_one_failed_night_is_made_up_for_before_the_proof_is_old(self) -> None:
        start, broken = date(2027, 1, 1), "web-app-matomo"
        held, today, seen = ledger(), start, {}
        nights: dict[str, int] = {}
        while today < start + 3 * MONTHS:
            _, turn = plan(self.tokens, self.roles, held, today)
            tried = dict.fromkeys(turn, today.isoformat())
            for app in turn:
                nights[app] = nights.get(app, 0) + 1
            won = [
                app for app in turn if app != broken and (app, nights[app]) != (GIT, 2)
            ]
            if GIT in won and GIT in seen:
                self.assertLessEqual(today - seen[GIT], OLDEST)
            seen |= dict.fromkeys(won, today)
            live = {app: {**PROOF, "date": tried[app]} for app in won}
            held = merged(held, ledger(tried=tried, live=live))
            today += timedelta(days=1)
        self.assertGreater(nights[GIT], 3)
        self.assertGreater(nights[broken], nights[GIT])
        self.assertGreaterEqual(3 * MONTHS // AGAIN, nights[broken])

    def test_a_proof_that_is_too_old_is_named(self) -> None:
        live = {GIT: PROOF}
        last = date.fromisoformat(PROOF["date"])
        self.assertEqual({}, overdue(ledger(live=live), last + OLDEST))
        late = overdue(ledger(live=live), last + OLDEST + timedelta(days=1))
        self.assertEqual({GIT: last}, late)

    def test_an_application_wazuh_cannot_find_anything_of_has_no_turn(self) -> None:
        today = date(2027, 1, 1)
        self.assertEqual([], next_apps([WATCHER], self.roles, ledger(), 3, today))


if __name__ == "__main__":
    unittest.main()
