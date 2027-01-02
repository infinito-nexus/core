from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from .monitoring._fake_monitoring import (
    AUTOMATION,
    ID,
    INVENTORY,
    LABEL,
    LOGIN,
    RELEASED,
    RELEASING,
    TOKEN,
    FakeBao,
    FakeCheckmk,
    apply,
    env,
    monitoring,
    name_of,
    planned_for,
    removed_plan,
)


class TestTheLastLine(unittest.TestCase):
    def test_the_last_line_reports_monitor_host(self) -> None:
        line = monitoring.result_line(
            planned_for(), True, {"changed": False, "kept": True}
        )
        self.assertEqual(
            line,
            json.dumps(
                {"workspace": ID, "host": "target", "checkmk": True, "prometheus": True}
            ),
        )

    def test_remove_reports_false(self) -> None:
        line = monitoring.result_line(
            removed_plan(),
            False,
            {"changed": True, "kept": False},
        )
        self.assertEqual(
            json.loads(line),
            {"workspace": ID, "host": "target", "checkmk": False, "prometheus": False},
        )


class TestThePreflight(unittest.TestCase):
    def preflight(self, bao, site, planned=None):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "plan.json"
            plan.write_text(json.dumps(planned or planned_for()))
            login = Path(tmp) / "login.json"
            code = monitoring.main(
                ["preflight", str(plan), str(login)],
                env(),
                stdout=out,
                api=site,
                bao=(LookupError, bao),
            )
            held = None
            if login.exists():
                written = login.read_text()  # nocheck: cache-read tempdir file
                held = json.loads(written)
        return code, out.getvalue(), held

    def test_a_label_bound_to_another_host_refuses_before_any_write(self) -> None:
        bao = FakeBao({**LOGIN, LABEL: {"host": "other"}})
        site = FakeCheckmk()
        code, out, held = self.preflight(bao, site)
        self.assertEqual(code, 2)
        self.assertEqual(
            json.loads(out)["refused"],
            "DNS_LABEL target is bound to host other, not to target",
        )
        self.assertEqual((bao.writes, site.calls, held), ([], [], None))

    def test_pending_changes_refuse_before_any_openbao_write(self) -> None:
        own = LOGIN["platform/monitoring/checkmk"]["username"]
        for pending, reason in (
            ("cmkadmin", "pending changes of another user"),
            (own, "pending changes of an earlier run"),
        ):
            with self.subTest(reason=reason):
                bao = FakeBao(LOGIN)
                site = FakeCheckmk()
                site.foreign = [pending]
                code, out, held = self.preflight(bao, site)
                self.assertEqual(code, 2)
                self.assertIn(reason, json.loads(out)["refused"])
                self.assertEqual((bao.writes, site.writes(), held), ([], [], None))

    def test_an_apply_on_a_released_host_refuses_at_the_preflight(self) -> None:
        bao = FakeBao({**LOGIN, RELEASED: {"proof": {}, "at": "earlier"}})
        site = FakeCheckmk()
        code, out, held = self.preflight(bao, site)
        self.assertEqual(code, 2)
        self.assertIn("was released in", json.loads(out)["refused"])
        self.assertEqual((bao.writes, site.calls, held), ([], [], None))

    def test_an_empty_tombstone_refuses_at_the_preflight_and_a_denied_read_fails(
        self,
    ) -> None:
        site = FakeCheckmk()
        code, out, held = self.preflight(FakeBao({**LOGIN, RELEASED: {}}), site)
        self.assertEqual(code, 2)
        self.assertIn("was released in", json.loads(out)["refused"])
        bao = FakeBao(LOGIN, failing={RELEASED: 403})
        code, out, held = self.preflight(bao, site)
        self.assertEqual((code, out, held, site.calls), (1, "", None, []))

    def test_negative_control_a_clean_site_hands_the_login_on(self) -> None:
        bao = FakeBao({**LOGIN, LABEL: {"host": "target"}})
        code, out, held = self.preflight(bao, FakeCheckmk())
        self.assertEqual((code, out, bao.writes), (0, "", []))
        self.assertEqual(
            held, {"checkmk": LOGIN["platform/monitoring/checkmk"], "held": False}
        )

    def test_it_hands_on_whether_an_earlier_apply_set_the_host_up(self) -> None:
        site = FakeCheckmk()
        apply(site)
        for bao, known in (
            (FakeBao(LOGIN), site),
            (FakeBao({**LOGIN, TOKEN: {"token": "t"}}), FakeCheckmk()),
        ):
            with self.subTest(hosts=list(known.hosts)):
                code, _, held = self.preflight(bao, known)
                self.assertEqual((code, held["held"]), (0, True))


class TestAFailedApply(unittest.TestCase):
    def keep(self, held, site, entries=LOGIN):
        """Args:
        held: whether an earlier apply set the host up.
        site: the Checkmk stand-in.
        entries: what OpenBao holds.

        Returns:
            The exit code of ``keep``.
        """
        with tempfile.TemporaryDirectory() as tmp:
            plan, login = Path(tmp) / "plan.json", Path(tmp) / "login.json"
            plan.write_text(json.dumps(planned_for()))
            account = {"username": AUTOMATION, "secret": "s"}
            login.write_text(json.dumps({"checkmk": account, "held": held}))
            return monitoring.main(
                ["keep", str(plan), str(login)],
                env(),
                stdout=io.StringIO(),
                api=site,
                bao=(LookupError, FakeBao(entries)),
            )

    def test_the_monitoring_of_an_earlier_apply_stays(self) -> None:
        site = FakeCheckmk()
        apply(site)
        site.pending = 2
        self.assertEqual(self.keep(True, site), 0)
        self.assertEqual((list(site.hosts), site.pending), ([name_of("target")], 0))

    def test_a_first_apply_is_taken_back(self) -> None:
        site = FakeCheckmk()
        self.assertEqual((self.keep(False, site), site.calls), (3, []))

    def test_a_released_host_or_a_destroyed_workspace_is_taken_back(self) -> None:
        destroyed = {path: LOGIN[path] for path in LOGIN if path != INVENTORY}
        for entries in (
            {**LOGIN, RELEASING: {}},
            {**LOGIN, RELEASED: {}},
            destroyed,
        ):
            with self.subTest(entries=sorted(entries)):
                self.assertEqual(self.keep(True, FakeCheckmk(), entries), 3)


if __name__ == "__main__":
    unittest.main()
