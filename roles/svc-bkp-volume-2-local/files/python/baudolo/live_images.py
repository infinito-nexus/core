from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

FLAG = "--images-no-stop-required"


def with_running_images(
    command: list[str], containers: list[str], ask: Callable[[list[str]], str | None]
) -> list[str]:
    """Return ``command`` with the images the live-copied containers run right now.

    The unit names the images of the release it was deployed with. Until an
    application is deployed too, its containers still run the previous version,
    which baudolo would take for one that has to stop.

    Args:
        command: the baudolo command line.
        containers: names of the containers that may be copied while they run.
        ask: runs a command and returns its stdout, or None when it fails.
    """
    if FLAG not in command:
        return command
    running = {
        (
            ask(["docker", "inspect", "--format", "{{.Config.Image}}", name]) or ""
        ).strip()
        for name in containers
    }
    cut = command.index(FLAG) + 1
    missing = sorted(running - {""} - set(command))
    return command[:cut] + missing + command[cut:]
