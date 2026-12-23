from __future__ import annotations

from typing import TYPE_CHECKING

from utils.roles.lifecycle_evidence.model import FAILED, MET, Criterion, role_file
from utils.roles.redeploy import TEST_CLI_DIR, TEST_ENV_TEMPLATE

if TYPE_CHECKING:
    from pathlib import Path

ENV_TEMPLATE = TEST_ENV_TEMPLATE
SCRIPT_DIR = TEST_CLI_DIR
SCRIPT = f"{SCRIPT_DIR}/test.sh"
CLI_FILES = (ENV_TEMPLATE, SCRIPT)


def cli_scripts(role_dir: Path) -> list[Path]:
    """
    Args:
        role_dir: the role directory.

    Returns:
        Every shell script below ``tests/e2e/cli/``, sorted.
    """
    return sorted((role_dir / SCRIPT_DIR).rglob("*.sh"))


def cli_criterion(role_dir: Path) -> Criterion:
    """
    Args:
        role_dir: the role directory.

    Returns:
        The ``cli`` criterion: met when the role ships the env template and
        the script that ``test-e2e-cli`` renders and runs for it.
    """
    links = tuple(role_file(role_dir, rel) for rel in CLI_FILES)
    missing = [rel for rel in CLI_FILES if not (role_dir / rel).is_file()]
    if missing:
        return Criterion("cli", FAILED, f"missing {', '.join(missing)}", links)
    return Criterion("cli", MET, f"ships {' and '.join(CLI_FILES)}", links)
