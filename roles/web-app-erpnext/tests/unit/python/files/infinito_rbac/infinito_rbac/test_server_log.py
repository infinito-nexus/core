from __future__ import annotations

import runpy
import sys
import unittest
from unittest.mock import patch

from . import APP_PACKAGE
from ._app import gunicorn_modules

ERROR = "Error handling request %s"


class FakeLogger:
    def __init__(self) -> None:
        self.lines: list[tuple[str, dict]] = []

    def exception(self, msg, *args, **kwargs) -> None:
        self.lines.append((msg % args, kwargs))


def _logger():
    with patch.dict(sys.modules, gunicorn_modules(FakeLogger)):
        return runpy.run_path(str(APP_PACKAGE / "server_log.py"))["QuerylessLogger"]()


def _app():
    raise OSError("the database is down")


def _failed_request(msg, *args, **kwargs):
    logger = _logger()
    try:
        _app()
    except OSError:
        logger.exception(msg, *args, **kwargs)
    return logger.lines


class TestQuerylessLogger(unittest.TestCase):
    def test_a_request_the_app_failed_on_loses_its_query_string(self) -> None:
        for target, written in (
            ("/api/method/x?key=wrong-secret", "/api/method/x"),
            ("/a?key=wrong-secret?key=wrong-secret", "/a"),
            ("/desk", "/desk"),
        ):
            with self.subTest(target=target):
                self.assertEqual(
                    [(f"Error handling request {written}", {})],
                    _failed_request(ERROR, target),
                )

    def test_the_options_and_a_line_without_values_stay(self) -> None:
        self.assertEqual(
            [("Exception in worker process", {"stack_info": True})],
            _failed_request("Exception in worker process", stack_info=True),
        )


if __name__ == "__main__":
    unittest.main()
