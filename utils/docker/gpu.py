from __future__ import annotations

import os
import subprocess


def accelerated() -> bool:
    """Returns:
    Whether Docker can hand an NVIDIA GPU to a container: ``INFINITO_GPU_COUNT``
    when set (``0`` or ``none`` is false), else the daemon's runtimes, false
    where no ``docker`` CLI answers.
    """
    reserved = (os.environ.get("INFINITO_GPU_COUNT") or "").strip()
    if reserved:
        return reserved not in ("0", "none")
    try:
        runtimes = subprocess.run(
            ["docker", "info", "--format", "{{json .Runtimes}}"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return False
    return "nvidia" in runtimes.stdout
