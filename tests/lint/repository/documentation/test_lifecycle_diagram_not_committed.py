from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.build.docs import markers
from cli.build.docs.lifecycle import BEGIN, DOC, END, render
from cli.build.docs.lifecycle.__main__ import main
from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles import lifecycle


def committed_block_problems(text: str) -> list[str]:
    """Args:
        text: the committed ``lifecycle.md``.

    Returns:
        One line per problem, empty when the file is clean.
    """
    return markers.committed_block_problems(text, begin=BEGIN, end=END)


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

    def test_the_committed_block_is_empty_and_the_markers_are_in_place(self) -> None:
        problems = committed_block_problems(read_text(str(PROJECT_ROOT / DOC)))
        self.assertEqual([], problems, "\n  ".join(problems))

    def test_a_committed_diagram_line_is_reported(self) -> None:
        text = f"# T\n{BEGIN}\n```mermaid\nflowchart LR\n```\n{END}\n"
        self.assertEqual(3, len(committed_block_problems(text)))

    def test_blank_lines_between_the_markers_are_accepted(self) -> None:
        self.assertEqual([], committed_block_problems(f"{BEGIN}\n\n{END}\n"))

    def test_a_missing_marker_is_reported(self) -> None:
        self.assertEqual(1, len(committed_block_problems(f"# T\n{BEGIN}\n")))
        self.assertEqual(1, len(committed_block_problems("# T\n")))

    def test_a_repeated_or_reversed_marker_is_reported(self) -> None:
        repeated = f"{BEGIN}\n{END}\n{BEGIN}\n{END}\n"
        self.assertEqual(1, len(committed_block_problems(repeated)))
        self.assertIn("follows", committed_block_problems(f"{END}\n{BEGIN}\n")[0])


if __name__ == "__main__":
    unittest.main()
