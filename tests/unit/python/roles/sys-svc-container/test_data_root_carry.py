from __future__ import annotations

import base64
import importlib.util
import json
import unittest
from typing import TYPE_CHECKING, Any

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path

_ROLE = PROJECT_ROOT / "roles" / "sys-svc-container"
_TASKS = _ROLE / "tasks"
_WRITER = _TASKS / "daemon_config.yml"
_VARIABLE = "SYS_SVC_CONTAINER_DATA_ROOT"
_CARRY = "📦 Carry a data-root someone else already set"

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
