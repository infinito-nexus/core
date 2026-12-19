from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from typing import Any

PROJECT_ROOT: Path = Path(__file__).resolve().parents[6]


def _ensure_repo_root_on_syspath() -> None:
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))


_ensure_repo_root_on_syspath()

from plugins.lookup.compose_volumes import compose_volumes  # noqa: E402
from utils.cache.yaml import load_yaml_str  # noqa: E402

DIR_VAR_LIB = os.environ["INFINITO_DIR_VAR_LIB"]


def call(applications: Any, application_id: str, **kwargs: Any) -> str:
    kwargs.setdefault("dir_var_lib", DIR_VAR_LIB)
    return compose_volumes(applications, application_id, **kwargs)


class ComposeVolumesCase(unittest.TestCase):
    def _parse_yaml(self, rendered: str) -> dict[str, Any]:
        self.assertIsInstance(rendered, str)
        data = load_yaml_str(rendered) if rendered.strip() else {}
        self.assertIsInstance(data, dict)
        self.assertIn("volumes", data)
        self.assertIsInstance(data["volumes"], dict)
        return data

    def _base_apps(self) -> dict[str, Any]:
        return {
            "app": {
                "services": {
                    "mariadb": {"enabled": False, "shared": False},
                    "redis": {"enabled": False},
                    "sso": {"enabled": False, "flavor": "oauth2"},
                }
            }
        }
