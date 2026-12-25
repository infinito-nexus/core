from __future__ import annotations

import tempfile
import unittest.mock as mock
from pathlib import Path
from typing import TYPE_CHECKING

from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.validation import invokable

if TYPE_CHECKING:
    import unittest
    from collections.abc import Mapping

DEPLOYED = "alpha beta rc stable"
OUTSIDE = {"web-app-mirofish": "pre-alpha", "dsk-mcp-remote": "pre-alpha"}


def stage_roles(case: unittest.TestCase, stages: Mapping[str, str]) -> Path:
    """
    Args:
        case: the test the roles last for.
        stages: role id -> ``lifecycle`` value of every role to write.

    Returns:
        the directory the stage filter reads its roles from until *case* ends.
    """
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    roles_dir = Path(tmp.name) / "roles"
    for role, stage in stages.items():
        services = roles_dir / role / ROLE_FILE_META_SERVICES
        services.parent.mkdir(parents=True)
        services.write_text(
            f"{entity_name(role)}:\n  lifecycle: {stage}\n", encoding="utf-8"
        )
    patcher = mock.patch.object(invokable, "_roles_dir", return_value=roles_dir)
    patcher.start()
    case.addCleanup(patcher.stop)
    return roles_dir
