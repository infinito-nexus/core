from __future__ import annotations

import os
import tempfile
import unittest.mock as mock
from pathlib import Path
from typing import TYPE_CHECKING

from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.validation import resources

if TYPE_CHECKING:
    import unittest
    from collections.abc import Mapping

LIMIT = "60GB"


def size_roles(case: unittest.TestCase, sizes: Mapping[str, str | int]) -> None:
    """
    Args:
        case: the test that runs on a hosted runner which offers ``LIMIT``.
        sizes: role id -> ``min_storage`` of every role the storage filter
            finds until *case* ends.
    """
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    roles_dir = Path(tmp.name) / "roles"
    for role, size in sizes.items():
        services = roles_dir / role / ROLE_FILE_META_SERVICES
        services.parent.mkdir(parents=True)
        services.write_text(
            f"{entity_name(role)}:\n  min_storage: {size}\n", encoding="utf-8"
        )
    hosted = {
        "GITHUB_ACTIONS": "true",
        "ACT": "",
        "INFINITO_REQUIRED_STORAGE": LIMIT,
    }
    for patcher in (
        mock.patch.object(resources, "_roles_root", return_value=roles_dir),
        mock.patch.dict(os.environ, hosted),
    ):
        patcher.start()
        case.addCleanup(patcher.stop)
