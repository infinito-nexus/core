from __future__ import annotations

import math
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from utils.env.context import BuildContext, EnvBuilder

KEY = "INFINITO_WORKER_CPU"
COMMENT = "90 % of the CPUs this process may run on, rounded up, when INFINITO_WORKER_ENABLED truthy, else 1 (sequential)."
_SHARE_PERCENT = 90


def _usable_cpus() -> int:
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def apply(eb: EnvBuilder, ctx: BuildContext) -> None:
    enabled = eb.get("INFINITO_WORKER_ENABLED").strip().lower()
    share = math.ceil(_usable_cpus() * _SHARE_PERCENT / 100)
    default = str(share) if enabled in {"1", "true", "yes", "on"} else "1"
    eb.setdefault(KEY, default, comment=COMMENT)
