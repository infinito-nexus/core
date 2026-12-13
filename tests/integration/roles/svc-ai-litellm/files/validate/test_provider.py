from __future__ import annotations

import importlib
import os
import unittest
from unittest.mock import patch

from utils.cache.files import read_text

_unit = importlib.import_module(
    "tests.unit.python.roles.svc-ai-litellm.files.validate.test_provider"
)
ROLE = _unit.ROLE
validation = _unit.validation


class TestValidateProvider(unittest.TestCase):
    setUp = _unit.TestValidateProvider.setUp

    def test_real_worker_process_executes_sdk_probe_in_isolation(self):
        payload = {
            "workers": 2,
            "models": [self.declaration, dict(self.declaration, alias="second")],
            "worker_source": read_text(
                str(ROLE / "files/python/validate/provider.py")
            ).replace(
                "from __future__ import annotations",
                'from __future__ import annotations\nimport sys,types\nsys.modules["litellm"] = types.SimpleNamespace(completion=lambda **kw: types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content="OK"))]))',
            ),
        }
        with patch.dict(os.environ, {"LITELLM_TIMEOUT": "60"}):
            result = validation.validate_all(payload, 60)
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["checks"]), 2)


if __name__ == "__main__":
    unittest.main()
