from __future__ import annotations

import io
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout
from typing import TYPE_CHECKING

from cli.administration.deploy.ci import gh
from cli.administration.deploy.ci.trigger import __main__ as trigger
from tests.utils.ci.job_names import deploy_job_name
from tests.utils.ci.run_name import render
from utils.github.variant import selection
from utils.github.variant.pools import ARCHITECTURES, DISTROS

if TYPE_CHECKING:
    from collections.abc import Callable


def _job(mode: str, app: str, conclusion: str, *, vpn: bool = False) -> dict:
    return {
        "name": deploy_job_name(mode, app, "0,1", vpn=vpn),
        "status": "completed",
        "conclusion": conclusion,
    }


def _green(app: str) -> dict:
    """The deploy job that proves the ranking row ``app#0``."""
    return {
        "name": deploy_job_name("docker", app, "0"),
        "status": "completed",
        "conclusion": "success",
    }


def _row(name: str, priority: str) -> dict:
    return {
        "apps": f"web-app-{name}",
        "variant": "0",
        "priority": priority,
        "clone": "false",
        "covered": "0",
    }


_JOBS = [
    _job("docker", "web-app-x", "success"),
    _job("swarm", "web-app-x", "failure"),
    _job("docker", "web-app-y", "failure"),
    _job("swarm", "web-app-y", "success"),
]

_AXES = f"%{DISTROS[0]}:{ARCHITECTURES[0]}"
"""The distro and architecture glyphs _JOBS carry, spelled back out as ASCII.
The filesystem is deliberately absent: a title states the assigned kind, not
the effective one, while the architecture is the machine the job really ran
on."""

_STILL = f"{selection.MIGRATION_SEPARATOR}off"

_FAILED_TOKENS = (
    f"web-app-x#0,1@swarm+clearnet{_AXES}&direct{_STILL}"
    f" web-app-y#0,1@compose+clearnet{_AXES}{_STILL}"
)
"""What _JOBS failed at, exactly: x in swarm, y in compose, both on variant
shard 0,1, both on the clearnet and both on the same distro. Only the swarm
row states its mesh state, because the mesh axis covers no other mode."""

_RUN_URL = "https://github.com/o/r/actions/runs/55"  # nocheck: url
_SOURCE_CONFIG = {
    "distros": "arch centos",
    "mode": "swarm",
    "lifecycles": "stable",
    "filesystem": "btrfs",
    "chunk_gate": "false",
    "workspace": "false",
}
_SOURCE_RUN = {"jobs": _JOBS, "displayTitle": render(_SOURCE_CONFIG)}
_NEVER = {"priority": "web-app-x web-app-never"}


def _refuse(
    broken: Callable[[selection.Pin], bool],
) -> Callable[..., tuple[list[str], list[str]]]:
    """Args:
    broken: whether the branch refuses one token.

    Returns:
        a ``validate.problems`` stand-in naming every token *broken* refuses.
    """

    def problems(tokens: str, *_args: object, **_kwargs: object) -> tuple:
        pins = selection.parse_list(tokens)
        return [f"{selection.describe(pin)} refused" for pin in pins if broken(pin)], []

    return problems


class _Stubbed(unittest.TestCase):
    def setUp(self) -> None:
        """Stub the validator: each real call runs a full role discovery.

        ``autospec`` keeps the call checked against the real signature, and
        ``test_priority_is_dispatched_with_the_axis_overrides`` runs the real
        one.
        """
        patcher = mock.patch.object(
            trigger.validate, "problems", autospec=True, return_value=([], [])
        )
        self.problems = patcher.start()
        self.addCleanup(patcher.stop)

    def assert_refused(self, argv: list[str], message: str) -> None:
        """Args:
        argv: the trigger's command line.
        message: what the argument error must say.
        """
        err = io.StringIO()
        with (
            mock.patch.object(gh, "current_branch") as branch,
            self.assertRaises(SystemExit) as ctx,
            redirect_stderr(err),
            redirect_stdout(io.StringIO()),
        ):
            trigger.main(argv)
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn(message, err.getvalue())
        branch.assert_not_called()
