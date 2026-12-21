"""Mode-switch SPOT: each per-role switch mapped to the global mode it falls back to.

A role reads a switch through ``lookup('<switch>')``, which answers
``services.<entity>.<switch>.enabled`` of the role's primary entity and the
global otherwise; a host overrides it at
``applications.<role>.services.<entity>.<switch>.enabled``.
"""

from __future__ import annotations

DEBUG_SWITCH = "debug"
VALIDATE_SWITCH = "validate"
MODE_SWITCHES: dict[str, str] = {DEBUG_SWITCH: "DEBUG", VALIDATE_SWITCH: "VALIDATE"}
