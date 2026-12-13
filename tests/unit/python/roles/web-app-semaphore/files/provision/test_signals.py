from __future__ import annotations

import signal
import threading
import unittest

from ._fake_provision import load

signals = load("provision.signals")


class TestEvery(unittest.TestCase):
    def test_a_raise_skips_no_later_item_and_chains_the_earlier_one(self) -> None:
        called = []

        def action(item):
            called.append(item)
            if item != "c":
                raise ValueError(item)

        with self.assertRaises(ValueError) as caught:
            signals.every(action, ["a", "b", "c"])
        self.assertEqual(called, ["a", "b", "c"])
        self.assertEqual(str(caught.exception), "b")
        self.assertEqual(str(caught.exception.__context__), "a")


class TestHandlersDeferred(unittest.TestCase):
    def setUp(self) -> None:
        self.ran: list[int] = []
        for signum in (signal.SIGUSR1, signal.SIGUSR2):
            self.addCleanup(signal.signal, signum, signal.signal(signum, self.handle))

    def handle(self, signum, _frame) -> None:
        self.ran.append(signum)

    def test_a_signal_in_the_body_reaches_its_handler_after_the_body(self) -> None:
        with signals.handlers_deferred():
            signal.raise_signal(signal.SIGUSR1)
            self.assertEqual(self.ran, [])
        self.assertEqual(self.ran, [signal.SIGUSR1])

    def test_two_signals_in_the_body_reach_their_handlers_in_order(self) -> None:
        with signals.handlers_deferred():
            signal.raise_signal(signal.SIGUSR2)
            signal.raise_signal(signal.SIGUSR1)
        self.assertEqual(self.ran, [signal.SIGUSR2, signal.SIGUSR1])

    def test_the_handlers_are_put_back(self) -> None:
        with signals.handlers_deferred():
            self.assertNotEqual(signal.getsignal(signal.SIGUSR1), self.handle)
        self.assertEqual(signal.getsignal(signal.SIGUSR1), self.handle)

    def test_off_the_main_thread_the_body_runs_undeferred(self) -> None:
        seen = []

        def body():
            with signals.handlers_deferred():
                seen.append(signal.getsignal(signal.SIGUSR1))

        worker = threading.Thread(target=body)
        worker.start()
        worker.join()
        self.assertEqual(seen, [self.handle])


if __name__ == "__main__":
    unittest.main()
