"""Exception: the package is registered in ``sys.modules`` by path instead of
through ``sys.path``, because the deploy copies it next to each consumer script
as the top-level ``git_forge``, and the tests and every script they load must
share that one copy.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from typing import TYPE_CHECKING

from tests.utils import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

PACKAGE_DIR: Path = (
    PROJECT_ROOT / "roles/sys-ctl-hlth-git-settings/files/python/git_forge"
)

if "git_forge" not in sys.modules:
    _spec = importlib.util.spec_from_file_location(
        "git_forge",
        PACKAGE_DIR / "__init__.py",
        submodule_search_locations=[str(PACKAGE_DIR)],
    )
    sys.modules["git_forge"] = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(sys.modules["git_forge"])

git_core = importlib.import_module("git_forge.core")
git_gitea = importlib.import_module("git_forge.gitea")
git_github = importlib.import_module("git_forge.github")
git_gitlab = importlib.import_module("git_forge.gitlab")


def load_script(name: str, path: Path) -> ModuleType:
    """
    Args:
        name: the module name to load it under.
        path: the script file, which imports git_forge.

    Returns:
        The executed script module.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


__all__ = [
    "PACKAGE_DIR",
    "git_core",
    "git_gitea",
    "git_github",
    "git_gitlab",
    "load_script",
]
