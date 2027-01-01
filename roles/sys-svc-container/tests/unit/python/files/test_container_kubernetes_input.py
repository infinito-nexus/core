from __future__ import annotations

import base64
import importlib.util
import os
import unittest

from . import PROJECT_ROOT

SOURCE = (
    PROJECT_ROOT / "roles/sys-svc-container/files/python/container_kubernetes_input.py"
)
spec = importlib.util.spec_from_file_location("container_kubernetes_input", SOURCE)
program = importlib.util.module_from_spec(spec)
spec.loader.exec_module(program)


class TestMarked(unittest.TestCase):
    def test_the_lines_before_the_mark_hold_the_whole_input(self) -> None:
        for parts in (
            [],
            [b""],
            [b"."],
            [b"a", b"b"],
            [b".\n" * 100, b"", b"\n"],
            [os.urandom(size) for size in (1, 56, 57, 58, 65536, 3)],
        ):
            with self.subTest(sizes=[len(part) for part in parts]):
                lines = b"".join(program.marked(parts)).splitlines()
                end = lines.index(b".")
                self.assertEqual(
                    b"".join(parts), base64.b64decode(b"".join(lines[:end]))
                )
                self.assertEqual([b"."], lines[end + 1 :])
                self.assertLessEqual(max(map(len, lines)), 76)


class TestInput(unittest.TestCase):
    def test_a_command_gets_what_its_options_ask_for(self) -> None:
        for head, interactive, wanted in (
            (b"", False, None),
            (b"--\n", False, (False, False, True)),
            (b"", True, (True, True, True)),
            (b"--\n", True, (True, True, True)),
        ):
            with self.subTest(head=head, interactive=interactive):
                self.give(b"")
                given = program.input_of(head, interactive, several=False)
                self.assertEqual(wanted, given and (given.live, given.mark, given.held))

    def test_several_pods_get_the_same_whole_input(self) -> None:
        self.give(b"for all")
        given = program.input_of(b"--\n", True, several=True)
        self.assertEqual((b"--\n", b"for all", False), given[:3])

    def give(self, data: bytes) -> None:
        """
        Args:
            data: what this process reads from its input until the test ends.
        """
        own = os.dup(0)
        self.addCleanup(os.close, own)
        self.addCleanup(os.dup2, own, 0)
        reader, writer = os.pipe()
        os.write(writer, data)
        os.close(writer)
        os.dup2(reader, 0)
        os.close(reader)


if __name__ == "__main__":
    unittest.main()
