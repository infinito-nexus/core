from __future__ import annotations

import importlib

_pure = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files._semaphore_fake"
)
CHANGELOG = _pure.CHANGELOG
FakeSemaphore = _pure.FakeSemaphore
PYTHON_DIR = _pure.PYTHON_DIR
SCRIPTS_DIR = _pure.SCRIPTS_DIR
SUSPENSION_REFUSALS = _pure.SUSPENSION_REFUSALS
WORKSPACE_ID = _pure.WORKSPACE_ID
