"""INFINITO_WORKER_CPU: CPU-count base for the worker SPOT chain.

Resolves to 95 % of ``os.cpu_count()``, rounded up, when
``INFINITO_WORKER_ENABLED`` is truthy, otherwise to ``1`` (sequential).
"""

from __future__ import annotations

import math
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from utils.env.context import BuildContext, EnvBuilder

KEY = "INFINITO_WORKER_CPU"
COMMENT = "95 % of the host CPUs, rounded up, when INFINITO_WORKER_ENABLED truthy, else 1 (sequential)."
# Exception: rounding up leaves small CI runners whole (4 -> 4) and keeps one of 20 threads free on agent hosts.
_SHARE_PERCENT = 95


def apply(eb: EnvBuilder, ctx: BuildContext) -> None:
    enabled = eb.get("INFINITO_WORKER_ENABLED").strip().lower()
    share = math.ceil((os.cpu_count() or 4) * _SHARE_PERCENT / 100)
    default = str(share) if enabled in {"1", "true", "yes", "on"} else "1"
    eb.setdefault(KEY, default, comment=COMMENT)
