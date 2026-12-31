from __future__ import annotations

import io
import runpy
import signal
import unittest
from unittest.mock import patch

from . import APP_PACKAGE

PROGRAM_OUTPUT = runpy.run_path(str(APP_PACKAGE / "program_output.py"))
LINE_MAX_BYTES = PROGRAM_OUTPUT["LINE_MAX_BYTES"]
PREFIX = PROGRAM_OUTPUT["PREFIX"].encode()
OTHER_CHILD = 41
PROGRAM = 42


class BrokenStream(io.BytesIO):
    def write(self, line) -> int:
        raise BrokenPipeError


class TestBeginnings(unittest.TestCase):
    def test_a_long_line_gives_its_beginning_and_the_next_line_stays_whole(
        self,
    ) -> None:
        long = b"e" * (3 * LINE_MAX_BYTES)
        self.assertEqual(
            [b"first\n", long[:LINE_MAX_BYTES], b"last"],
            list(
                PROGRAM_OUTPUT["beginnings"](io.BytesIO(b"first\n" + long + b"\nlast"))
            ),
        )


class TestMarked(unittest.TestCase):
    def test_a_control_character_becomes_visible_text(self) -> None:
        for sent, shown in (
            (b"eve\rsignin\x1b[2K\n", b"eve\\rsignin\\x1b[2K"),
            ("eve\u2028signin\n".encode(), b"eve\\u2028signin"),
            (b"eve\xff\r\n", b"eve\\xff"),
        ):
            with self.subTest(sent=sent):
                self.assertEqual(PREFIX + shown + b"\n", PROGRAM_OUTPUT["marked"](sent))

    def test_a_long_line_ends_with_a_whole_character(self) -> None:
        for padding in ("", "e"):
            with self.subTest(padding=padding):
                line = PROGRAM_OUTPUT["marked"](
                    (padding + "\u00fc" * LINE_MAX_BYTES).encode()
                )
                self.assertLessEqual(len(line), LINE_MAX_BYTES)
                self.assertGreater(len(line), LINE_MAX_BYTES - 3)
                self.assertTrue(line.decode().endswith("\u00fc\n"))


class TestCopy(unittest.TestCase):
    def test_a_log_that_is_gone_does_not_block_the_program(self) -> None:
        source = io.BytesIO(b"first\nsecond\n")
        PROGRAM_OUTPUT["copy"](source, BrokenStream())
        self.assertEqual(b"", source.read())


class TestExitCode(unittest.TestCase):
    def test_the_program_decides_and_not_another_child(self) -> None:
        for status, code in ((3 << 8, 3), (signal.SIGTERM, 128 + signal.SIGTERM)):
            with (
                self.subTest(status=status),
                patch("os.wait", side_effect=[(OTHER_CHILD, 0), (PROGRAM, status)]),
            ):
                self.assertEqual(code, PROGRAM_OUTPUT["exit_code"](PROGRAM))


if __name__ == "__main__":
    unittest.main()
