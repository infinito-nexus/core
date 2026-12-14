from __future__ import annotations

import posixpath
from typing import Any


def wazuh_agent_log_files(
    collected: list[dict[str, Any]], docker_root: str
) -> list[dict[str, str]]:
    """Return the agent's file sources of every collected app that logs to a volume.

    Args:
        collected: ``wazuh_ruleset``'s ``collected`` entries, each with its
            ``program`` and its ``files`` (``{volume, pattern}``).
        docker_root: Docker's root directory on this host (``DockerRootDir``).

    Returns:
        ``[{location, program}]``: ``location`` is the pattern inside the
        volume's data directory, ``program`` the app's tag the agent labels
        the lines with.
    """
    return [
        {
            "location": posixpath.join(
                docker_root, "volumes", source["volume"], "_data", source["pattern"]
            ),
            "program": app["program"],
        }
        for app in collected
        for source in app.get("files") or []
    ]


class FilterModule:
    def filters(self):
        return {"wazuh_agent_log_files": wazuh_agent_log_files}
