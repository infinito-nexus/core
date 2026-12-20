from __future__ import annotations

import posixpath
from typing import Any


def wazuh_agent_log_files(
    collected: list[dict[str, Any]], docker_root: str
) -> list[dict[str, str]]:
    """
    Args:
        collected: ``wazuh_ruleset``'s ``collected`` entries, each with its
            ``program`` and its ``files``: ``{volume, pattern, rotate}`` for a
            file on a volume, ``{path, rotate}`` for a file at a host path.
        docker_root: Docker's root directory on this host (``DockerRootDir``).

    Returns:
        The agent's file sources of every collected app that logs to a volume,
        as ``[{location, program, rotate}]``: ``location`` is the host path the
        agent reads (a volume pattern inside the volume's data directory),
        ``program`` the app's tag the agent labels the lines with, ``rotate``
        whether the host rotates the file.
    """
    return [
        {
            "location": source.get("path")
            or posixpath.join(
                docker_root, "volumes", source["volume"], "_data", source["pattern"]
            ),
            "program": app["program"],
            "rotate": bool(source.get("rotate")),
        }
        for app in collected
        for source in app.get("files") or []
    ]


class FilterModule:
    def filters(self):
        return {"wazuh_agent_log_files": wazuh_agent_log_files}
