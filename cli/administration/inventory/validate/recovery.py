from __future__ import annotations

import shlex
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def provision_command(
    inv_dir: str | Path, host: str, applications: Sequence[str], source: str | Path
) -> str:
    """
    Args:
        inv_dir: the inventory directory.
        host: the inventory hostname that lacks something.
        applications: the applications to provision.
        source: the inventory file that names the host.

    Returns:
        The command line, the paths only a person knows as placeholders.
    """
    return (
        f"infinito administration inventory provision {shlex.quote(str(inv_dir))} "
        f"--host {host} "
        f"--include {','.join(applications) or '<application ids>'} "
        f"--inventory-file <scratch copy of {source}> "
        "--vault-password-file <vault password file>"
    )
