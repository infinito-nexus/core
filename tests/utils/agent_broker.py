"""The programs of the agent broker, loaded beside the packages of the repository
that carry the same names."""

from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
import unittest.mock
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    from collections.abc import Iterator
    from types import ModuleType

ROLE = PROJECT_ROOT / "roles/svc-ai-agent-broker"
ROLE_FILES = ROLE / "files"
BROKER_DIR = ROLE_FILES / "python"
PROGRAMS = (
    *sorted((ROLE_FILES / "shell/pods").glob("*.sh")),
    PROJECT_ROOT / "roles/sys-svc-compose/files/shell/kubernetes/await_rules.sh",
)


def declared() -> dict:
    """
    Returns:
        What the role of the broker says about its own service.
    """
    return load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["agent-broker"]


def load_module(name: str, **known: ModuleType) -> ModuleType:
    """
    Args:
        name: a module of the broker.
        known: the modules it imports under a name the repository uses as well.

    Returns:
        The module.
    """
    path = BROKER_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"broker_{name}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load: {path}")
    module = importlib.util.module_from_spec(spec)
    with (
        unittest.mock.patch.object(sys, "path", [str(BROKER_DIR), *sys.path]),
        unittest.mock.patch.dict(sys.modules, known),
    ):
        spec.loader.exec_module(module)
    return module


@contextmanager
def programs_of(pods: ModuleType) -> Iterator[None]:
    """
    Args:
        pods: the module that reads what a pod runs before its agent, from where
            the image of the broker keeps it.
    """
    with tempfile.TemporaryDirectory() as folder:
        for program in PROGRAMS:
            shutil.copy(program, folder)
        with unittest.mock.patch.object(pods, "STEPS", Path(folder)):
            yield
