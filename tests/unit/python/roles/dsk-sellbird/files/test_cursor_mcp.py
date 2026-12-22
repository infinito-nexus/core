from __future__ import annotations

import importlib.util
import json
import stat
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/dsk-sellbird/files/python/cursor_mcp.py"
ENTRY = {
    "command": "/home/ada/.local/share/sellbird/venv/bin/python",
    "args": ["-P", "-m", "sellbird", "mcp"],
    "env": {"SELLBIRD_HOME": "/home/ada/.local/share/sellbird"},
}
FOREIGN = {
    "theme": "dark",
    "mcpServers": {
        "github": {"command": "gh-mcp", "args": []},
        "sellbird": {"command": "/old/python", "args": []},
    },
}


def _load():
    spec = importlib.util.spec_from_file_location("sellbird_cursor_mcp", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


cursor_mcp = _load()


class TestCursorMerge(unittest.TestCase):
    def setUp(self) -> None:
        self.path = (
            Path(self.enterContext(tempfile.TemporaryDirectory()))
            / ".cursor"
            / "mcp.json"
        )

    def _document(self) -> dict:
        text = self.path.read_text()  # nocheck: cache-read  tempdir file rewritten
        return json.loads(text)

    def test_foreign_entries_and_keys_survive_and_only_sellbird_changes(self) -> None:
        self.path.parent.mkdir()
        self.path.write_text(json.dumps(FOREIGN), encoding="utf-8")
        self.assertTrue(cursor_mcp.apply(self.path, "sellbird", ENTRY))
        data = self._document()
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["mcpServers"]["github"], FOREIGN["mcpServers"]["github"])
        self.assertEqual(data["mcpServers"]["sellbird"], ENTRY)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_a_missing_file_is_created_and_a_rerun_is_unchanged(self) -> None:
        self.assertTrue(cursor_mcp.apply(self.path, "sellbird", ENTRY))
        self.assertEqual(self._document(), {"mcpServers": {"sellbird": ENTRY}})
        self.assertFalse(cursor_mcp.apply(self.path, "sellbird", ENTRY))

    def test_a_loose_mode_is_tightened_even_when_the_content_matches(self) -> None:
        cursor_mcp.apply(self.path, "sellbird", ENTRY)
        self.path.chmod(0o644)
        self.assertTrue(cursor_mcp.apply(self.path, "sellbird", ENTRY))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_the_entry_runs_the_sellbird_mcp_module(self) -> None:
        cursor_mcp.apply(self.path, "sellbird", ENTRY)
        entry = self._document()["mcpServers"]["sellbird"]
        self.assertIn("-m sellbird mcp", " ".join(entry["args"]))


if __name__ == "__main__":
    unittest.main()
