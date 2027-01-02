from __future__ import annotations

import importlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from utils.cache.files import read_text

from . import PROJECT_ROOT

without_login = importlib.import_module(
    "roles.web-app-openbao.tests.integration.python._shell_environ"
).without_login

SHELL = PROJECT_ROOT / "roles/web-app-openbao/files/shell"
FAKE_BAO = (
    PROJECT_ROOT / "roles/web-app-openbao/tests/integration/python/fixtures/kv_bao.sh"
)
LOGIN = json.dumps({"role_id": "r", "secret_id": "s"})
HELD = {"token_id": "t-1", "secret": "s-held-5c2e"}
KV = ("sh", "-c", read_text(str(SHELL / "kv.sh")), "openbao-kv")


def run(
    command: tuple[str, ...], answer: str, *lines: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """
    Args:
        command: the command to run beside the fake OpenBao.
        answer: what the fake holds: held, missing, sealed or denied.
        lines: the stdin lines.

    Returns:
        The finished run and, per bao call, ``<token>|<arguments>`` and
        ``stdin|<line>`` for a call that reads one.
    """
    with tempfile.TemporaryDirectory() as scratch:
        (Path(scratch) / "bao").symlink_to(FAKE_BAO)
        calls = Path(scratch) / "calls"
        result = subprocess.run(
            command,
            input="".join(f"{line}\n" for line in lines),
            capture_output=True,
            check=False,
            env={
                **without_login(),
                "PATH": f"{scratch}{os.pathsep}{os.environ['PATH']}",
                "FAKE_KV": answer,
                "FAKE_BAO_CALLS": str(calls),
            },
            text=True,
            timeout=60,
        )
        made = read_text(str(calls)).splitlines() if calls.exists() else []
    return result, made
