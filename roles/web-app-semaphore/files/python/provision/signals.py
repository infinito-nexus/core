from __future__ import annotations

import contextlib
import signal
import threading


def every(action, items):
    """Args:
        action: called with each of ``items`` in turn, also after an earlier
            call raised.
        items: a sequence.

    Raises:
        The last exception a call raised, the earlier ones as its context.
    """
    if items:
        try:
            action(items[0])
        finally:
            every(action, items[1:])


@contextlib.contextmanager
def handlers_deferred():
    """Returns:
    A context whose body no Python signal handler interrupts; on exit each
    handler is put back, and each signal that arrived during the body
    reaches its handler, the last exception one raised propagating with the
    earlier ones as its context.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    handlers = {
        signum: handler
        for signum in signal.valid_signals()
        if callable(handler := signal.getsignal(signum))
    }
    arrived = []
    deferring = True

    def deferred(signum, frame):
        if deferring:
            arrived.append(signum)
        else:
            handlers[signum](signum, frame)

    try:
        for signum in handlers:
            signal.signal(signum, deferred)
        yield
    finally:
        deferring = False
        try:
            every(lambda pair: signal.signal(*pair), list(handlers.items()))
        finally:
            every(signal.raise_signal, list(dict.fromkeys(arrived)))
