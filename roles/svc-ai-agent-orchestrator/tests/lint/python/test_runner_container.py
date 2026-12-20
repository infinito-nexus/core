from __future__ import annotations

import ast
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.infra import RUNNER_CONTAINER_KEY

ROLE = PROJECT_ROOT / "roles" / "svc-ai-agent-orchestrator"
SERVER = ROLE / "files" / "python" / "server.py"


def _env_reads(source: str) -> set[str]:
    """Args:
        source: Python source of the server.

    Returns:
        Every literal key the server reads through ``ENV.get``.
    """
    return {
        node.args[0].value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "ENV"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }


class TestRunnerContainerWired(unittest.TestCase):
    def test_the_server_reads_the_same_key(self) -> None:
        self.assertIn(RUNNER_CONTAINER_KEY, _env_reads(read_text(str(SERVER))))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
