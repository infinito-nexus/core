from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING

from utils.failover.inventory import engine_consumers
from utils.failover.swarm import shell
from utils.roles.entity.name import entity_name

if TYPE_CHECKING:
    from collections.abc import Callable

UNIT_PROPERTIES = ("Result", "ExecMainStatus", "ExecMainExitTimestamp")
JOURNAL_LINES = 200
KEPT_LINES = 20
SERVICE_LOG_LINES = 300
SERVICE_LOG_TIMEOUT_S = 60
LINE_WIDTH = 300
SECURITY_EVENT = re.compile(r"\((security|tls|auth)\.[a-z0-9-]+\)")


def systemd_lines(
    journal: str, unit: str, own_prefixes: tuple[str, ...] = ()
) -> list[str]:
    """Return the lines of a unit's journal that cannot carry a credential.

    Args:
        journal: ``journalctl --output cat`` of the unit.
        unit: the unit name.
        own_prefixes: line prefixes of wrappers whose report lines are fixed
            text plus names, paths and exit codes.

    Returns:
        The last ``KEPT_LINES`` matching lines.
    """
    starts = (f"{unit}: ", f"Failed to start {unit}", *own_prefixes)
    kept = [line for line in journal.splitlines() if line.startswith(starts)]
    return kept[-KEPT_LINES:]


def security_events(log: str) -> list[str]:
    """Return the structured security, TLS and authentication events of a service log.

    Args:
        log: ``docker service logs`` output.

    Returns:
        The last ``KEPT_LINES`` event lines, each cut to ``LINE_WIDTH``.
    """
    kept = [
        line[:LINE_WIDTH] for line in log.splitlines() if SECURITY_EVENT.search(line)
    ]
    return kept[-KEPT_LINES:]


def unit_failure(node: str, unit: str, own_prefixes: tuple[str, ...] = ()) -> list[str]:
    """Return a unit's result properties and credential-free journal lines on ``node``.

    Args:
        node: DinD container of the lab node.
        unit: systemd unit name.
        own_prefixes: see :func:`systemd_lines`.
    """
    status = shell.run(
        [
            "docker",
            "exec",
            node,
            "systemctl",
            "show",
            unit,
            *(f"--property={name}" for name in UNIT_PROPERTIES),
        ],
        check=False,
    ).splitlines()
    journal = shell.run(
        [
            "docker",
            "exec",
            node,
            "journalctl",
            "--unit",
            unit,
            "--lines",
            str(JOURNAL_LINES),
            "--output",
            "cat",
            "--no-pager",
        ],
        check=False,
    )
    return [line for line in status if line] + systemd_lines(
        journal, unit, own_prefixes
    )


def guarded(name: str, read: Callable[..., list[str]], *args: object) -> list[str]:
    """Return ``read(*args)``, or one line naming why it could not be read.

    Args:
        name: what is read, for the line.
        read: returns the diagnostic lines.
        args: passed to ``read``.
    """
    try:
        return read(*args)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return [f"{name}: diagnostics unavailable ({type(exc).__name__})"]


class Diagnostics:
    def _failed_units(self, node: str) -> list[str]:
        listing = shell.run(
            [
                "docker",
                "exec",
                node,
                "systemctl",
                "list-units",
                "--state=failed",
                "--plain",
                "--no-legend",
                "--no-pager",
            ],
            check=False,
        )
        return [line.split()[0] for line in listing.splitlines() if line.strip()]

    def _consumer_stacks(self) -> list[str]:
        apps = engine_consumers(self._inventory().load(), self.role)
        return [entity_name(app) for app in apps]

    def _node_notes(self, node: str) -> list[str]:
        return [
            f"{node} {unit}: {line}"
            for unit in self._failed_units(node)
            for line in unit_failure(node, unit)
        ]

    def _stack_notes(self, stack: str) -> list[str]:
        tasks = self._on_manager(
            "docker",
            "stack",
            "ps",
            stack,
            "--no-trunc",
            "--format",
            "{{.Name}} {{.Node}} {{.DesiredState}} {{.CurrentState}} {{.Error}}",
            check=False,
        ).splitlines()
        notes = [f"{stack} task: {line}" for line in tasks[:KEPT_LINES]]
        for service in self._stack_services(stack):
            log = shell.execute(
                [
                    "docker",
                    "exec",
                    self._manager(),
                    "docker",
                    "service",
                    "logs",
                    "--timestamps",
                    "--no-task-ids",
                    "--tail",
                    str(SERVICE_LOG_LINES),
                    service,
                ],
                timeout=SERVICE_LOG_TIMEOUT_S,
            )
            events = security_events(f"{log.stdout}\n{log.stderr}")
            notes.extend(f"{service}: {line}" for line in events)
        return notes

    def _consumer_notes(self) -> list[str]:
        notes: list[str] = []
        for stack in self._consumer_stacks():
            notes.extend(guarded(stack, self._stack_notes, stack))
        return notes

    def deploy_diagnostics(self) -> list[str]:
        """Returns: the failed units of every live node and the state of the engine's consumers."""
        notes: list[str] = []
        for node in [*self.live_managers(), self.spare]:
            notes.extend(guarded(node, self._node_notes, node))
        notes.extend(guarded("consumers", self._consumer_notes))
        return notes
