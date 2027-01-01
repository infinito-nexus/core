"""An election that gives up no confirmed write and lets no two instances write.

It differs from :class:`.elector.Elector` in five points:

- Nobody ranks an instance that may still receive writes from the old writer.
  Every follower stops receiving as soon as somebody else has the lease, so the
  old writer finds nobody left who could confirm a write.
- An instance that holds the lease and still has received writes to apply keeps
  it, renews it and opens afterwards. It never opens before.
- Every write carries the term of the lease its writer had. Without it, a write
  nobody confirmed and a later one could have the same place in the log, and an
  instance that holds the first would count as one that holds the second. An
  engine opens for one term only and starts anew before it goes on.
- A fence in a thread of its own ends an engine that is still open when its
  lease runs out, whatever the loop waits for.
- An instance that holds the only copy does not open. A write would wait for a
  second copy, and the copy for the end of that write. So the instance gives a
  copy first, and a writer whose followers all lost theirs starts anew for it.
"""

from __future__ import annotations

import abc
import logging
import os
import signal
import threading
import time
from typing import TYPE_CHECKING

from .elector import YIELD_TICKS, Elector, FatalError
from .lock import LockError
from .roles import RestartRequired, Role, RoleError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from typing import Any

    from .lock import TermLock

LOG = logging.getLogger("infinito_elector")
FENCE_SECONDS = 13
FENCE_LOOK_SECONDS = 0.25
PATIENCE_SECONDS = 20
SILENT_ENGINE_SECONDS = 20
RETRY_NOW_SECONDS = 0.2


def boot_seconds() -> float:
    """
    Returns:
        Seconds that go on while the machine sleeps, unlike the monotonic clock.
    """
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def end_engine(pid: int) -> None:
    """
    Args:
        pid: the process of the engine, which has no time to end by itself.
    """
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        LOG.info("the engine has ended already")


class SealedRole(Role):
    """An engine that can stop receiving before it is ranked."""

    @abc.abstractmethod
    def recover(self) -> bool:
        """Apply what the instance had received before it started.

        Returns:
            Whether everything is applied. Until then nobody may rank it.
        """

    @abc.abstractmethod
    def seal(self) -> None:
        """Receive no more writes from anybody. Repeatable."""

    @abc.abstractmethod
    def has_applied(self) -> bool:
        """Whether every received write is applied."""

    @abc.abstractmethod
    def may_lead(self, ranks: Mapping[str, Any], term: int) -> bool:
        """Whether no confirmed write can be missing from the ranked instances.

        Args:
            ranks: the rank of this instance and of every peer that is sealed.
            term: another number each time this instance takes the lease. What a
                peer said in an earlier term may be wrong by now.
        """

    @abc.abstractmethod
    def is_alone(self, ranks: Mapping[str, Any]) -> bool:
        """Whether this engine wants a second copy of each write and has none.

        Args:
            ranks: what :meth:`may_lead` took.
        """

    @abc.abstractmethod
    def offer_copy(self) -> None:
        """Let an empty instance copy this one, which is closed. Repeatable."""

    @abc.abstractmethod
    def is_abandoned(self) -> bool:
        """Whether a write waits for a second copy that no instance can hold, for
        all the others are empty. The next start then keeps the waiting writes:
        they are in no other log that could contradict them."""

    @abc.abstractmethod
    def last_term(self) -> int:
        """The highest term of which this instance holds a write, 0 without any."""

    @abc.abstractmethod
    def begin_term(self, term: int) -> None:
        """
        Args:
            term: every write after the next opening has to carry it, and a write
                of a higher term outranks one of a lower term.
        """

    @abc.abstractmethod
    def is_current(self) -> bool:
        """Whether a follower receives from its writer and keeps up with it."""


class SealedElector(Elector):
    """
    Args:
        end: ends the engine at once, without waiting for it.
        fence_seconds: seconds after the last successful renewal at which an
            engine that is still open is ended. MUST be shorter than the lease.
        options: what :class:`.elector.Elector` takes. ``clock`` has to go on
            while the machine sleeps.
    """

    lock: TermLock
    role: SealedRole

    def __init__(
        self,
        *args: Any,
        end: Callable[[], None],
        fence_seconds: float = FENCE_SECONDS,
        **options: Any,
    ) -> None:
        super().__init__(*args, **{"clock": boot_seconds, **options})
        if not self.renew_deadline < fence_seconds < self.lease_seconds:
            raise ValueError("the fence must fall between the deadline and the lease")
        self.end = end
        self.fence_seconds = fence_seconds
        self.open = False
        self.opened = False
        self.leading = False
        self.recovered = False
        self.current_at = float("-inf")
        self.answered_at = float("-inf")
        self.stalled_since = float("-inf")
        self.renewal_failed = False

    def ready(self) -> bool:
        """What ``GET /ready`` answers: the instance is the writer, or a follower
        that kept up with it a moment ago."""
        return self.serving_writer() or (
            not self.holding and self.clock() - self.current_at < self.renew_deadline
        )

    def fence(self) -> bool:
        """End the engine when it is open and its lease runs out.

        Returns:
            Whether it had to.
        """
        if not self.open or self.clock() - self.renewed_at < self.fence_seconds:
            return False
        LOG.error("the lease runs out and the engine is still open, ending it")
        self.end()
        self.open = False
        return True

    def watch_over(self, stop: threading.Event) -> None:
        """Call :meth:`fence` until *stop* is set."""
        while not stop.wait(FENCE_LOOK_SECONDS):
            self.fence()

    def step_down(self) -> None:
        self.leading = False
        try:
            super().step_down()
        except FatalError:
            if self.open:
                self.end()
            raise
        self.open = False

    def _renew(self) -> None:
        started = self.clock()
        super()._renew()
        self.renewal_failed = self.holding and self.renewed_at < started
        if not self.holding or self.renewal_failed:
            return
        if not self.leading:
            self._take_over()
        elif self.writable_seen:
            self.answered_at = self.clock()
            if self.role.is_abandoned():
                self.end()
                raise FatalError(
                    "a write waits and every other instance is empty; starting "
                    "closed, so that one of them can take a copy"
                )
        elif self.clock() - self.answered_at >= SILENT_ENGINE_SECONDS:
            self.end()
            raise FatalError("the engine of the writer does not answer any more")

    def _announce(self) -> None:
        if self.leading:
            super()._announce()

    def _compete(self) -> None:
        """
        Raises:
            RestartRequired: this engine was open for writes.
        """
        if self.opened:
            raise RestartRequired(
                f"{self.host_id} was the writer; restarting so recovery drops the "
                "writes no replica confirmed"
            )
        if not self.role.is_ready_to_compete():
            return
        self._ensure_read_only()
        try:
            self.recovered = self.recovered or self.role.recover()
            if not self.recovered:
                return
            self._follow_or_acquire()
        except RoleError as error:
            LOG.warning("cannot go on yet: %s", error)
        except LockError as error:
            LOG.warning("coordination store unreachable: %s", error)

    def _follow_or_acquire(self) -> None:
        holder = self.lock.holder()
        if holder not in (None, self.host_id):
            self.role.follow(holder)
            self.role.watch()
            if self.role.is_current():
                self.current_at = self.clock()
            return
        started = self.clock()
        if started < self._yield_until or not self.lock.acquire(self.role.last_term()):
            return
        self.holding = True
        self.renewed_at = self.stalled_since = started
        self._take_over()

    def _leave(self, reason: object) -> None:
        LOG.warning("leaving the lease to another instance: %s", reason)
        self.step_down()
        self._yield_until = self.clock() + YIELD_TICKS * self.retry_seconds

    def _take_over(self) -> None:
        """One step from holding the lease to being open for writes.

        Only applying what was received may take as long as it needs. Whatever
        else keeps this instance from opening may not hold up the others.
        """
        try:
            obstacle = self._open()
        except (RoleError, LockError) as error:
            obstacle = str(error)
        if self.leading or not self.holding:
            return
        if not obstacle:
            self.stalled_since = self.clock()
        elif self.clock() - self.stalled_since >= PATIENCE_SECONDS:
            self._leave(obstacle)
        else:
            LOG.warning("cannot open yet: %s", obstacle)

    def _open(self) -> str:
        """
        Returns:
            What keeps the instance from opening, nothing while it applies.
        """
        self.role.seal()
        own = self.role.rank()
        ranks = {self.host_id: own, **self.role.peer_ranks()}
        if max(ranks.values()) > own:
            self._leave("it has more writes")
            return ""
        if not self.role.may_lead(ranks, self.lock.term):
            return f"only {', '.join(sorted(ranks))} can be ranked"
        if not self.role.has_applied():
            LOG.info("applying the received writes before opening")
            return ""
        if self.role.is_alone(ranks):
            self.role.offer_copy()
            return ""
        if not self._within_deadline():
            return "the lease was not renewed in time"
        self.role.begin_term(self.lock.term)
        self.open = self.opened = True
        self.role.become_writer()
        self.leading = True
        self.answered_at = self.clock()
        self._observe_writable()
        self._announce()
        LOG.info("%s is the writer, ranked %s", self.host_id, ranks)
        return ""

    def run(
        self,
        stop: threading.Event,
        wait: Callable[[float], object] | None = None,
    ) -> None:
        """
        Args:
            stop: set by the SIGTERM handler.
            wait: pause between ticks; defaults to ``stop.wait``. A renewal that
                failed is repeated at once: another server of the store may answer.
        """
        pause = wait or stop.wait
        ended = threading.Event()
        threading.Thread(target=self.watch_over, args=(ended,), daemon=True).start()
        try:
            super().run(
                stop,
                lambda seconds: pause(
                    RETRY_NOW_SECONDS if self.renewal_failed else seconds
                ),
            )
        finally:
            ended.set()
