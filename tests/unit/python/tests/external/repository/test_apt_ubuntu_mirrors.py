from __future__ import annotations

import unittest
import unittest.mock

from tests.external.repository import test_apt_ubuntu_mirrors as mirrors

PRIMARY = "http://ports.ubuntu.com/ubuntu-ports/"
ALIAS = "http://us.ports.ubuntu.com/ubuntu-ports/"


def _took(mirror: str, seconds: float | None) -> mirrors.Measurement:
    return mirrors.Measurement(mirror, seconds, None, "probe")


class TestSlowFirstMirror(unittest.TestCase):
    def _order_after(
        self, first: float | None, again: float | None
    ) -> tuple[list[str], unittest.mock.Mock]:
        answered = [_took(ALIAS, 0.2)]
        with (
            unittest.mock.patch.object(mirrors.time, "sleep") as sleep,
            unittest.mock.patch.object(
                mirrors, "_measure", return_value=_took(PRIMARY, again)
            ),
        ):
            settled = mirrors._settled(_took(PRIMARY, first))
            return mirrors._order_problems(settled, answered), sleep

    def test_a_slow_window_that_passes_asks_for_no_edit(self) -> None:
        problems, sleep = self._order_after(11.5, 0.3)
        self.assertEqual(problems, [])
        sleep.assert_called_once_with(mirrors.REMEASURE_AFTER_SECONDS)

    def test_a_mirror_that_stays_slow_still_asks_for_the_edit(self) -> None:
        problems, _ = self._order_after(11.5, 9.0)
        self.assertEqual(len(problems), 1)
        self.assertIn(f"move it behind {ALIAS}", problems[0])

    def test_a_mirror_that_stops_answering_still_asks_for_the_edit(self) -> None:
        problems, _ = self._order_after(None, None)
        self.assertEqual(len(problems), 1)
        self.assertIn("took no answer", problems[0])

    def test_a_fast_first_mirror_is_measured_once(self) -> None:
        problems, sleep = self._order_after(0.4, 99.0)
        self.assertEqual(problems, [])
        sleep.assert_not_called()

    def test_the_list_check_judges_the_second_measurement(self) -> None:
        calls: list[str] = []

        def measure(mirror: str) -> mirrors.Measurement:
            calls.append(mirror)
            slow = mirror == PRIMARY and calls.count(PRIMARY) == 1
            return _took(mirror, 11.5 if slow else 0.2)

        with (
            unittest.mock.patch.object(mirrors.time, "sleep"),
            unittest.mock.patch.object(mirrors, "_measure", side_effect=measure),
            unittest.mock.patch.object(mirrors, "_pinned_hosts", return_value=set()),
            unittest.mock.patch.object(mirrors, "_official_hosts", return_value=None),
            unittest.mock.patch.object(
                mirrors, "env_setting", return_value=f"{PRIMARY} {ALIAS}"
            ),
        ):
            mirrors.TestAptUbuntuMirrors()._check(
                "INFINITO_APT_UBUNTU_PORTS_MIRRORS", "ports.ubuntu.com"
            )
        self.assertEqual(calls.count(PRIMARY), 2)


if __name__ == "__main__":
    unittest.main()
