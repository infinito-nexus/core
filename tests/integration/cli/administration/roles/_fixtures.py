from __future__ import annotations

import importlib
import os
import subprocess
from typing import TYPE_CHECKING

from utils.roles.mapping import (
    ROLE_FILE_META_MAIN,
    ROLE_FILE_TASKS_MAIN,
    ROLE_FILE_VARS_MAIN,
)

if TYPE_CHECKING:
    from pathlib import Path

_unit = importlib.import_module("tests.unit.python.cli.administration.roles._fixtures")

ROLE = _unit.ROLE
ROLE_PATH = _unit.ROLE_PATH
declaration = _unit.declaration
inventory = _unit.inventory
local_role = _unit.local_role
roles_dir = _unit.roles_dir
write = _unit.write

_ENV = {
    **{key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull,
}


def git(cwd: Path, *args: str) -> str:
    """Run git in *cwd* with a throwaway identity and no signing.

    Args:
        cwd: the repository.
        args: the git subcommand and its arguments.
    """
    return subprocess.run(
        [
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "tag.gpgsign=false",
            *args,
        ],
        cwd=cwd,
        env=_ENV,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def role_repo(root: Path, application_id: str = ROLE) -> Path:
    """A repository whose tag ``v1.0.0`` holds the role and whose branch ``feature`` moved on.

    The repository root declares ``version = "1.0.0"`` in ``Cargo.toml``.

    Args:
        root: directory the repository is created in.
        application_id: the ``vars/main.yml`` application_id of the role.
    """
    repo = root / "repo"
    write(repo / "README.md", "repository root\n")
    write(repo / "Cargo.toml", '[package]\nname = "demo"\nversion = "1.0.0"\n')
    write(repo / ROLE_PATH / ROLE_FILE_META_MAIN, "galaxy_info: {}\n")
    write(repo / ROLE_PATH / ROLE_FILE_VARS_MAIN, f"application_id: {application_id}\n")
    write(repo / ROLE_PATH / ROLE_FILE_TASKS_MAIN, "release: v1\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "v1")
    git(repo, "tag", "v1.0.0")
    git(repo, "checkout", "-q", "-b", "feature")
    write(repo / ROLE_PATH / ROLE_FILE_TASKS_MAIN, "release: feature\n")
    git(repo, "commit", "-q", "-am", "feature")
    return repo
