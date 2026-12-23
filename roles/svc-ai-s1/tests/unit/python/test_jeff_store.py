# covers: roles/svc-ai-s1/** roles/svc-ai-s1/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-ai-models/tests/unit/python/__init__.py roles/svc-ai-models/tests/unit/python/test_engine_gates.py
from __future__ import annotations

import importlib
import unittest
from pathlib import PurePosixPath

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

gates = importlib.import_module(
    "roles.svc-ai-models.tests.unit.python.test_engine_gates"
)

ROLE = "svc-ai-s1"
VOLUMES = PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_VOLUMES
ONNX_LINE = "JEFF_ONNX_PATH={{ S1_JEFF_ONNX_PATH }}\n"
ONNX_FILE = "encoder.int8.onnx"


def _model_root() -> str:
    (mount,) = load_yaml_str(read_text(str(VOLUMES)))["models"]["mounts"]
    return mount["target"]


def _onnx_file(env_template: str) -> PurePosixPath:
    """Args:
        env_template: the role's env template.

    Returns:
        The file the onnx backend loads, or exports to when it is missing:
        ``JEFF_ONNX_PATH``, else ``onnx/<file>`` below ``JEFF_MODEL``.
    """
    texts = gates.sources(ROLE)
    values = gates.resolve(
        ROLE,
        texts["vars"],
        ("S1_ARTEFACTS", "S1_STORED", "S1_JEFF_MODEL_SOURCE", "S1_JEFF_ONNX_PATH"),
        {
            "S1_FLAVOR": "onnx",
            "S1_JEFF_MODEL_PATH": "/opt/jeff",
            "S1_MODEL_ROOT": _model_root(),
        },
        {"model": gates.ENTRY},
    )
    env = gates.env_entries(env_template, values)
    if env.get("JEFF_ONNX_PATH"):
        return PurePosixPath(env["JEFF_ONNX_PATH"])
    return PurePosixPath(env["JEFF_MODEL"], "onnx", ONNX_FILE)


class TestJeffReadsTheStore(unittest.TestCase):
    def test_the_onnx_export_lands_on_the_writable_model_mount(self) -> None:
        path = _onnx_file(gates.sources(ROLE)["env"])
        self.assertTrue(path.is_relative_to(_model_root()), path)
        self.assertFalse(path.is_relative_to(gates.STORE), path)

    def test_negative_control_an_onnx_path_left_to_jeff_lands_in_the_store(
        self,
    ) -> None:
        env = gates.sources(ROLE)["env"]
        dropped = env.replace(ONNX_LINE, "")
        self.assertNotEqual(dropped, env)
        path = _onnx_file(dropped)
        self.assertTrue(path.is_relative_to(gates.STORE), path)


if __name__ == "__main__":
    unittest.main()
