from __future__ import annotations

import base64
import os
import select
import signal
import sys
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

BLOCK = 65536
LINE = 57


class Input(NamedTuple):
    """
    Attributes:
        head: the lines the shell in the container reads for itself.
        body: the part of the input that is known.
        live: whether the input of this program follows it.
        mark: whether the pod is told where the input ends.
        held: whether the pipe stays open until its reader has gone.
    """

    head: bytes
    body: bytes
    live: bool
    mark: bool

    @property
    def held(self) -> bool:
        return self.mark or not self.live


def blocks(given: Input, target: int) -> Iterator[bytes]:
    """
    Args:
        given: the input.
        target: the descriptor of the pipe the input goes to.

    Yields:
        Each part of the input, until it ends or nobody reads the pipe any more.
    """
    yield given.body
    watch = select.poll()
    watch.register(target, 0)
    watch.register(0, select.POLLIN)
    while given.live and target not in dict(watch.poll()):
        block = os.read(0, BLOCK)
        if not block:
            return
        yield block


def marked(parts: Iterable[bytes]) -> Iterator[bytes]:
    """
    Args:
        parts: the parts of an input.

    Yields:
        The same as lines of base64, and two lines that hold a dot behind the last
        one, for a ``sed`` that handles a line only once it has read the next.
    """
    rest = b""
    for part in parts:
        rest += part
        whole = len(rest) - len(rest) % LINE
        yield base64.encodebytes(rest[:whole])
        rest = rest[whole:]
    yield base64.encodebytes(rest) + b".\n" * 2


def write_input(given: Input, target: int) -> None:
    """
    Args:
        given: the input.
        target: the descriptor of the pipe it goes to.
    """
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    parts = blocks(given, target)
    with os.fdopen(target, "wb", closefd=False) as pipe:
        pipe.write(given.head)
        for part in marked(parts) if given.mark else parts:
            pipe.write(part)
            pipe.flush()
        if given.held:
            watch = select.poll()
            watch.register(target, 0)
            watch.poll()


def feed(given: Input) -> None:
    """Make stdin deliver the input, from a process of its own.

    Args:
        given: the input. The caller ends when it breaks off, so that nobody takes
            the part that arrived for the whole.
    """
    reader, writer = os.pipe()
    caller = os.getpid()
    if os.fork() == 0:
        try:
            os.close(reader)
            write_input(given, writer)
        except OSError as error:
            print(f"[container] the input broke off: {error}", file=sys.stderr)
            sys.stderr.flush()
            if os.getppid() == caller:
                os.kill(caller, signal.SIGTERM)
        finally:
            os._exit(0)
    os.close(writer)
    os.dup2(reader, 0)
    os.close(reader)


def input_of(head: bytes, interactive: bool, several: bool) -> Input | None:
    """
    Args:
        head: the lines the shell in the container reads for itself.
        interactive: whether the command gets the input of this program.
        several: whether more than one pod gets it.

    Returns:
        What each pod gets. A terminal gets no mark, so that what is typed there
        arrives line by line.
    """
    if interactive and several:
        with os.fdopen(0, "rb", closefd=False) as own:
            return Input(head, own.read(), live=False, mark=True)
    if interactive and os.isatty(0):
        return Input(head, b"", live=True, mark=False) if head else None
    if head or interactive:
        return Input(head, b"", live=interactive, mark=interactive)
    return None
