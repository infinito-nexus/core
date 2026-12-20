"""Find the adapter's audit record of the contract probe's read call.

Reads the sidecar's log on stdin and prints one line starting with ``OK``,
``REJECTED`` or ``PENDING``; only ``OK`` exits 0.

Environment:
    MCP_AUDIT_CONSUMER: the consumer the probe's derived bearer resolves to.
    MCP_CORRELATION_ID: the ``X-Correlation-Id`` the probe sent.
    MCP_READ_TOOL:      the tool the probe called.
"""

from __future__ import annotations

import json
import os
import sys

OK = "OK"
PENDING = "PENDING"
REJECTED = "REJECTED"


def records(lines):
    """Yield every JSON object in a log, one per line.

    Args:
        lines: the sidecar's log lines; anything that is not a JSON object is
            skipped, because the adapter shares its stdout with the runtime.
    """
    for line in lines:
        try:
            parsed = json.loads(line)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            yield parsed


def verdict(lines, consumer, correlation_id, tool):
    """Return ``(marker, message)`` for the probe's audit records.

    Args:
        lines: the sidecar's log lines.
        consumer: the consumer the record must name.
        correlation_id: the id the probe sent with every request.
        tool: the tool the probe called.

    Returns:
        ``OK`` once an ``ok`` record of ``tool`` names ``consumer``,
        ``REJECTED`` when the probe's records name only other consumers, and
        ``PENDING`` while no record of the probe has reached the log.
    """
    probe = [r for r in records(lines) if r.get("correlation_id") == correlation_id]
    if any(
        r.get("consumer") == consumer
        and r.get("tool") == tool
        and r.get("status") == "ok"
        for r in probe
    ):
        return OK, f"the {tool} call of {correlation_id} is audited as {consumer}"
    named = sorted({str(r.get("consumer")) for r in probe})
    if any(name != consumer for name in named):
        return REJECTED, (
            f"the {tool} call of {correlation_id} is audited as {named}, "
            f"not as {consumer}"
        )
    return PENDING, f"no ok audit record of {tool} carries {correlation_id} yet"


def main():
    marker, message = verdict(
        sys.stdin,
        os.environ["MCP_AUDIT_CONSUMER"],
        os.environ["MCP_CORRELATION_ID"],
        os.environ["MCP_READ_TOOL"],
    )
    print(f"{marker} {message}")
    sys.exit(0 if marker == OK else 1)


if __name__ == "__main__":
    main()
