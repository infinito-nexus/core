from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.build.docs.lifecycle import BEGIN, DOC, END, render
from cli.build.docs.lifecycle.__main__ import main
from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles import lifecycle


class TestLifecycleDiagramNotCommitted(unittest.TestCase):
    def test_the_docs_build_adds_only_the_diagram_to_the_committed_doc(self) -> None:
        committed = read_text(str(PROJECT_ROOT / DOC))
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / Path(DOC).name
            doc.write_text(committed, encoding="utf-8")
            try:
                main(["--doc", str(doc)])
            except ValueError as error:
                self.fail(f"the docs build cannot render into {DOC}: {error}")
            built = doc.read_text(encoding="utf-8")  # nocheck: cache-read
        stripped = built.replace(f"\n{render(lifecycle.load())}\n\n", "", 1)
        self.assertEqual(
            committed,
            stripped,
            f"{DOC} must keep exactly one empty {BEGIN} ... {END} block: the "
            "documentation build renders the diagram into it, so anything "
            "committed there is overwritten.",
        )


if __name__ == "__main__":
    unittest.main()
