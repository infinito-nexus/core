"""Hand a cache a forked worker filled to its parent and so to later workers."""

from __future__ import annotations

import contextlib
import fcntl
import io
import os
import pickle
import struct
import tempfile
from importlib import import_module
from typing import IO, TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator

END = struct.Struct("Q")


class Reports:
    """What the workers of one parent built."""

    def __init__(self) -> None:
        self.parent: int | None = None
        self.taken = END.size

    def listen(self) -> None:
        """Open the file; from now on this process takes what is reported."""
        if self.parent == os.getpid():
            return
        self.file: IO[bytes] = tempfile.TemporaryFile(buffering=0)  # noqa: SIM115
        self.taken = END.size
        os.pwrite(self.file.fileno(), END.pack(self.taken), 0)
        self.parent = os.getpid()

    @contextlib.contextmanager
    def _alone(self) -> Iterator[None]:
        fcntl.lockf(self.file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.lockf(self.file, fcntl.LOCK_UN)

    def _end(self) -> int:
        return END.unpack(os.pread(self.file.fileno(), END.size, 0))[0]

    def built(self, module: str, cache: str, key: str, value: Any) -> None:
        """
        Args:
            module: the module that owns the cache.
            cache: the name of the dictionary in that module.
            key: the key of the entry this process just built.
            value: the entry; it holds no credential, because it reaches a disk.
        """
        if self.parent in (None, os.getpid()):
            return
        entry = pickle.dumps((module, cache, key, value))
        with contextlib.suppress(OSError), self._alone():
            end = self._end()
            if os.pwrite(self.file.fileno(), entry, end) == len(entry):
                os.pwrite(self.file.fileno(), END.pack(end + len(entry)), 0)

    def take(self) -> None:
        """Store every entry a worker reported since the last call."""
        if self.parent != os.getpid():
            return
        with self._alone():
            end = self._end()
        size = end - self.taken
        entries = io.BytesIO(os.pread(self.file.fileno(), size, self.taken))
        self.taken = end
        while entries.tell() < size:
            module, cache, key, value = pickle.load(entries)  # noqa: S301 - written by a forked worker to a file without a name
            getattr(import_module(module), cache)[key] = value


REPORTS = Reports()
