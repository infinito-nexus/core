from __future__ import annotations

from utils.roles.applications.wazuh.monitoring import (
    PROBE_ATTACK,
    PROBE_CVE,
    PROBE_LOGIN,
    PROBE_SHELL,
)

PROBE_REQUEST = "normal request"
PROBES = (PROBE_REQUEST, PROBE_ATTACK, PROBE_LOGIN, PROBE_SHELL, PROBE_CVE)
NOT_PROVEN = "not proven"
FOUND_BY = {
    PROBE_ATTACK: ("sql-injection", "cross-site-scripting", "path-traversal", "probe"),
    PROBE_SHELL: ("container/shell",),
    PROBE_CVE: ("critical-vulnerability",),
}

__all__ = [
    "FOUND_BY",
    "NOT_PROVEN",
    "PROBES",
    "PROBE_ATTACK",
    "PROBE_CVE",
    "PROBE_LOGIN",
    "PROBE_REQUEST",
    "PROBE_SHELL",
]
