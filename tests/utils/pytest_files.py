from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

MARK = "TEST-FILE "


class Unloaded(pytest.File):
    def collect(self) -> Iterable[pytest.Item]:
        print(f"\n{MARK}{self.path.relative_to(self.config.rootpath)}", flush=True)
        return []


def pytest_pycollect_makemodule(
    module_path: Path, parent: pytest.Collector
) -> Unloaded:
    return Unloaded.from_parent(parent, path=module_path)
