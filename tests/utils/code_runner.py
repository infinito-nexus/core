from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path

RUN_SCRIPT = "scripts/tests/code/run.sh"
LEDGER_LIB = "scripts/tests/ledger/lib.sh"
NO_OP = PROJECT_ROOT / "tests/integration/scripts/tests/code/fixtures/run/noop.sh"


def fill_checkout(root: Path) -> None:
    """
    Args:
        root: an empty directory; it gets the runner and its ledger library,
            an environment loader that sets nothing, and a ``bin/make`` and a
            dev-extras installer that do nothing.
    """
    for script in (RUN_SCRIPT, LEDGER_LIB):
        (root / script).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(PROJECT_ROOT / script, root / script)
    loader = root / "scripts/meta/env/load.sh"
    loader.parent.mkdir(parents=True)
    loader.write_text(":\n")
    for tool in ("scripts/install/dev-extras.sh", "bin/make"):
        (root / tool).parent.mkdir(parents=True, exist_ok=True)
        (root / tool).symlink_to(NO_OP)
