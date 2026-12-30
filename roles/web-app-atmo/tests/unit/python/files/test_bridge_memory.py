# covers: roles/web-app-atmo/files/python/bridge_memory.py roles/web-app-atmo/files/sql/bridge_memory.sql roles/web-app-atmo/tests/unit/python/files/fixtures/bridge/state.sql roles/web-app-atmo/tests/unit/python/files/fixtures/bridge/memory.json
"""The state the former bridge left is read as the memory the sync goes on with."""

import importlib.util
import io
import json
import sqlite3
import tempfile
import unittest.mock
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = PROJECT_ROOT / "roles" / "web-app-atmo"
FIXTURES = Path(__file__).parent / "fixtures" / "bridge"
STATEMENT = read_text(str(ROLE / "files" / "sql" / "bridge_memory.sql"))
VOLUME = "atmo_bridge_state"

_SPEC = importlib.util.spec_from_file_location(
    "bridge_memory_under_test", ROLE / "files" / "python" / "bridge_memory.py"
)
bridge_memory = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(bridge_memory)


class TestBridgeMemory(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.host = {"volume ls": VOLUME, "ps": "", "volume inspect": folder.name}

    def _container(self, *arguments: str) -> str:
        return next(
            answer
            for command, answer in self.host.items()
            if " ".join(arguments).startswith(command)
        )

    def _write_state(self) -> None:
        with closing(sqlite3.connect(self.root / bridge_memory.DATABASE)) as state:
            state.executescript(read_text(str(FIXTURES / "state.sql")))

    def _run(self) -> tuple[int, object, str]:
        out, errors = io.StringIO(), io.StringIO()
        with (
            unittest.mock.patch.object(bridge_memory, "_container", self._container),
            redirect_stdout(out),
            redirect_stderr(errors),
        ):
            status = bridge_memory.main(VOLUME, STATEMENT)
        return status, json.loads(out.getvalue() or "null"), errors.getvalue()

    def test_every_pair_and_every_revision_is_carried_over(self) -> None:
        self._write_state()
        expected = json.loads(read_text(str(FIXTURES / "memory.json")))
        self.assertEqual(self._run(), (0, expected, ""))

    def test_nothing_is_read_while_the_former_bridge_still_runs(self) -> None:
        self._write_state()
        self.host["ps"] = "4f1d2c"
        status, memory, errors = self._run()
        self.assertEqual((status, memory), (1, None))
        self.assertIn("still in use by 4f1d2c", errors)

    def test_a_host_without_a_former_bridge_has_no_memory(self) -> None:
        self.assertEqual(self._run(), (0, None, ""))
        self.host["volume ls"] = "atmo_data"
        self.assertEqual(self._run(), (0, None, ""))

    def test_a_broken_state_is_an_error_and_no_empty_memory(self) -> None:
        (self.root / bridge_memory.DATABASE).touch()
        with self.assertRaises(sqlite3.OperationalError):
            self._run()


if __name__ == "__main__":
    unittest.main()
