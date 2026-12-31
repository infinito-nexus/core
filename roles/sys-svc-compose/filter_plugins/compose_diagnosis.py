from __future__ import annotations

from typing import Any

MARKER = "diagnose:"


def _lines(result: dict[str, Any] | None, *streams: str) -> list[str]:
    """
    Args:
        result: a registered script or command result; over SSH a script answers
            with one merged stream in ``stdout``, locally the gates write to
            ``stderr``.
        streams: the streams to read.

    Returns:
        Its output lines, without the blank ones. Only a line feed ends a line,
        so a log line cannot pose as a line of the report.
    """
    text = "\n".join(str((result or {}).get(stream) or "") for stream in streams)
    return [line.rstrip() for line in text.split("\n") if line.strip()]


def _node_lines(node: dict[str, Any]) -> list[str]:
    """
    Args:
        node: the result ``diagnose.sh containers`` left on one node.

    Returns:
        What to print for the node, nothing when it held no container.
    """
    if node.get("unreachable"):
        return ["not reachable, so nothing was read there"]
    lines = _lines(node, "stdout")
    if not lines and node.get("rc") != 0:
        return [f"the diagnosis itself failed, exit code {node.get('rc')}"]
    return lines


def diagnose_targets(gate: dict[str, Any] | None) -> list[str]:
    """
    Args:
        gate: the registered result of the failed gate.

    Returns:
        The ``container ps`` filters its ``diagnose:`` lines name, in the order
        the gate wrote them, each one once.
    """
    named = [
        target
        for line in _lines(gate, "stdout", "stderr")
        if line.startswith(MARKER)
        for target in line.removeprefix(MARKER).split()
    ]
    return list(dict.fromkeys(named))


def diagnosis_report(
    nodes: list[dict[str, Any]],
    subject: str,
    gate: dict[str, Any] | None,
    tasks: dict[str, Any] | None,
) -> str:
    """
    Args:
        nodes: the ``results`` of the per-node loop over ``diagnose.sh containers``.
        subject: what did not come up.
        gate: the registered result of the failed gate.
        tasks: the registered result of ``diagnose.sh tasks``.

    Returns:
        The verdict of the gate, the swarm tasks and one section per node that
        held a container or could not be asked.
    """
    said = _lines(gate, "stdout", "stderr")
    verdict = [line for line in said if not line.startswith(MARKER)]
    sections = [[f"{subject} did not come up.", *verdict]]
    if states := _lines(tasks, "stdout"):
        sections.append(states)
    sections.extend(
        [f"node {node['diagnose_node']}", *lines]
        for node in nodes
        if (lines := _node_lines(node))
    )
    return "\n\n".join("\n".join(section) for section in sections)


class FilterModule:
    def filters(self):
        return {
            "diagnose_targets": diagnose_targets,
            "diagnosis_report": diagnosis_report,
        }
