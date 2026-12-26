"""Put the container wrapper into a folder the way the tasks of the role do."""

from __future__ import annotations

import shutil
from pathlib import Path

from jinja2 import Environment

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "sys-svc-container"


def install(folder: Path) -> None:
    """
    Args:
        folder: takes the place of the folder of ``BIN_CONTAINER``.
    """
    environment = Environment()  # noqa: S701  renders a path, no HTML
    environment.filters["dirname"] = lambda path: str(Path(path).parent)
    environment.filters["path_join"] = lambda parts: str(Path(*parts))
    for task in load_yaml_any(str(ROLE / "tasks" / "00_core.yml")):
        step = task.get("ansible.builtin.copy")
        if not step or "BIN_CONTAINER" not in step["dest"]:
            continue
        target = environment.from_string(step["dest"]).render(
            BIN_CONTAINER=str(folder / "container")
        )
        shutil.copy(ROLE / "files" / step["src"], target)
        Path(target).chmod(int(step["mode"], 8))
