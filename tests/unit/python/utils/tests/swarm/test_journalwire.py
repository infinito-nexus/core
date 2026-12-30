# covers: utils/tests/swarm/journalwire.py
from __future__ import annotations

import contextlib
import io
import os
import threading
import time
import unittest
import unittest.mock as mock

from utils.tests.swarm import journalwire


class _Clock:
    def __init__(self, ticks: list[float]) -> None:
        self._ticks = iter(ticks)

    def __call__(self) -> float:
        return next(self._ticks)


class TestThrottle(unittest.TestCase):
    def _run(self, lines: list[str], ticks: list[float], burst: int) -> list[str]:
        out: list[str] = []
        journalwire.throttle(
            lines, out.append, _Clock(ticks), burst=burst, window_s=10.0
        )
        return out

    def test_records_within_the_burst_are_framed_and_printed(self) -> None:
        out = self._run(["kernel: a\n", "systemd[1]: b\n"], [0.0, 1.0, 2.0], burst=5)
        self.assertEqual(
            out,
            [
                "=== swarm-matrix: journal: kernel: a ===",
                "=== swarm-matrix: journal: systemd[1]: b ===",
            ],
        )

    def test_the_surplus_of_a_window_is_counted_then_reported(self) -> None:
        out = self._run(["a", "b", "c", "d"], [0.0, 1.0, 2.0, 3.0, 11.0], burst=2)
        self.assertEqual(
            out,
            [
                "=== swarm-matrix: journal: a ===",
                "=== swarm-matrix: journal: b ===",
                "=== swarm-matrix: journal: 1 record(s) suppressed ===",
                "=== swarm-matrix: journal: d ===",
            ],
        )


class _Pipe:
    def __init__(self, payload: bytes) -> None:
        read_fd, self.write_fd = os.pipe()
        os.write(self.write_fd, payload)
        self.reader = os.fdopen(read_fd, "rb")

    def close_writer(self) -> None:
        os.close(self.write_fd)


class _FakeJournal:
    def __init__(self, lines: list[str]) -> None:
        self._pipe = _Pipe("".join(lines).encode())
        self.stdout = self._pipe.reader
        self.terminated = threading.Event()

    def terminate(self) -> None:
        self.terminated.set()

    def wait(self, timeout: float) -> int:
        self._pipe.close_writer()
        return 0


class TestRecords(unittest.TestCase):
    def test_lines_are_yielded_until_the_follower_ends(self) -> None:
        pipe = _Pipe(b"kernel: a\nsystemd[1]: b\n")
        pipe.close_writer()
        with pipe.reader:
            got = list(
                journalwire.records(pipe.reader.fileno(), threading.Event(), 0.05)
            )
        self.assertEqual(got, ["kernel: a", "systemd[1]: b"])

    def test_stop_ends_the_stream_while_the_follower_stays_silent(self) -> None:
        pipe = _Pipe(b"")
        stop = threading.Event()
        stop.set()
        with pipe.reader:
            got = list(journalwire.records(pipe.reader.fileno(), stop, 0.05))
        pipe.close_writer()
        self.assertEqual(got, [])


class TestJournalwire(unittest.TestCase):
    def test_it_streams_the_journal_and_returns_although_the_follower_lives_on(
        self,
    ) -> None:
        fake = _FakeJournal(["kernel: Oops\n"])
        stop = threading.Event()
        buffer = io.StringIO()
        with (
            mock.patch.object(
                journalwire.subprocess, "Popen", return_value=fake
            ) as popen,
            mock.patch.object(journalwire, "JOURNAL_POLL_S", 0.05),
            contextlib.redirect_stdout(buffer),
        ):
            wire = threading.Thread(target=journalwire.journalwire, args=(stop,))
            wire.start()
            deadline = time.monotonic() + 5
            while (
                "kernel: Oops" not in buffer.getvalue() and time.monotonic() < deadline
            ):
                time.sleep(0.01)
            stop.set()
            wire.join(timeout=5)
        self.assertFalse(wire.is_alive())
        self.assertTrue(fake.terminated.is_set())
        self.assertEqual(popen.call_args.args[0], journalwire.JOURNAL_CMD)
        self.assertIn("journal: kernel: Oops", buffer.getvalue())

    def test_a_missing_journalctl_is_reported_not_raised(self) -> None:
        buffer = io.StringIO()
        with (
            mock.patch.object(
                journalwire.subprocess, "Popen", side_effect=OSError("no sudo")
            ),
            contextlib.redirect_stdout(buffer),
        ):
            journalwire.journalwire(threading.Event())
        self.assertIn("journal stream unavailable: no sudo", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
