from __future__ import annotations

import base64
import importlib.util
import json
import unittest
from pathlib import Path
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT, iter_project_files

_ROLE = PROJECT_ROOT / "roles" / "sys-svc-container"
_TASKS = _ROLE / "tasks"
_WRITER = _TASKS / "daemon_config.yml"
_VARIABLE = "SYS_SVC_CONTAINER_DATA_ROOT"
_READ = "🔎 Read the docker daemon config already on this host"
_CARRY = "📦 Carry a data-root someone else already set"
_RENDER = "🧩 Render the container daemon config"

_spec = importlib.util.spec_from_file_location(
    "daemon_config", _ROLE / "filter_plugins" / "daemon_config.py"
)
daemon_config = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(daemon_config)


def _tasks(path: Path) -> list[dict[str, Any]]:
    """
    Args:
        path: a task file of the role.

    Returns:
        Its tasks, trusted as templates.
    """
    return DataLoader().load_from_file(str(path), trusted_as_template=True) or []


def _names(path: Path) -> list[str]:
    """
    Args:
        path: a task file of the role.

    Returns:
        The unrendered names of its tasks.
    """
    return [task.get("name", "") for task in _tasks(path)]


def _setters(path: Path) -> list[str]:
    """
    Args:
        path: a task file of the role.

    Returns:
        The names of its tasks that set the data-root fact.
    """
    return [
        task.get("name", "")
        for task in _tasks(path)
        if _VARIABLE in (task.get("ansible.builtin.set_fact") or {})
    ]


def _carried(slurped: dict[str, Any]) -> str:
    """
    Args:
        slurped: the registered result of the read task.

    Returns:
        The data-root the carry task hands the template.
    """
    carry = {task.get("name"): task for task in _tasks(_WRITER)}.get(_CARRY)
    if carry is None:
        raise AssertionError(f"{_WRITER.name} has no task '{_CARRY}'")
    templar = Templar(
        loader=DataLoader(),
        variables={
            "sys_svc_container_daemon_current": daemon_config.daemon_config_parsed(
                slurped
            )
        },
    )
    return templar.template(
        trust_as_template(carry["ansible.builtin.set_fact"][_VARIABLE])
    )


def _slurp(config: dict[str, Any]) -> dict[str, Any]:
    """
    Args:
        config: the parsed daemon.json on the host.

    Returns:
        The result slurp registers for that file.
    """
    raw = json.dumps(config).encode()
    return {"content": base64.b64encode(raw).decode(), "encoding": "base64"}


class TestDataRootCarry(unittest.TestCase):
    def test_the_writer_reads_the_data_root_before_it_renders(self) -> None:
        names = _names(_WRITER)
        self.assertLess(names.index(_READ), names.index(_CARRY))
        self.assertLess(
            names.index(_CARRY),
            names.index(_RENDER),
            "daemon.json.j2 reads the data-root, so every path that includes "
            "daemon_config.yml, bare kata and agent-broker hosts too, must set it first",
        )

    def test_only_the_writer_sets_the_data_root(self) -> None:
        paths = sorted(
            path
            for path in map(Path, iter_project_files(extensions=(".yml",)))
            if path.is_relative_to(_TASKS)
        )
        setters = {
            path.relative_to(_TASKS).as_posix(): _setters(path)
            for path in paths
            if _setters(path)
        }
        self.assertEqual(setters, {"daemon_config.yml": [_CARRY]})

    def test_an_operator_data_root_is_kept(self) -> None:
        self.assertEqual(
            _carried(_slurp({"data-root": "/srv/docker", "log-driver": "json-file"})),
            "/srv/docker",
        )

    def test_a_file_without_a_data_root_carries_none(self) -> None:
        self.assertEqual(_carried(_slurp({"log-driver": "json-file"})), "")

    def test_an_absent_file_carries_none(self) -> None:
        self.assertEqual(
            _carried(
                {"failed": True, "msg": "file not found: /etc/docker/daemon.json"}
            ),
            "",
        )


if __name__ == "__main__":
    unittest.main()
