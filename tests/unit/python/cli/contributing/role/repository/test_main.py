# covers: roles/** templates/roles/licenses/** templates/roles/repository/** templates/roles/types/common/** templates/roles/types/system-service/**
from __future__ import annotations

import contextlib
import io
import json
import unittest
import unittest.mock as mock

from cli.contributing.role.repository.__main__ import main
from cli.contributing.role.repository.manifest import fields

from ._fixtures import SYSTEM_SERVICE, RepositoryCase, data


class TestMain(RepositoryCase, unittest.TestCase):
    def _run(self, argv: list[str], stdin: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            self.core(),
            mock.patch("sys.stdin", io.StringIO(stdin)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_schema_prints_every_repository_field(self):
        code, out, _err = self._run(["schema"], "")
        names = {item["name"] for item in json.loads(out)}
        self.assertEqual((0, set()), (code, {item.name for item in fields()} - names))

    def test_render_prints_the_repository_root_first(self):
        code, out, _err = self._run(
            ["render", "--target", str(self.target)], json.dumps(SYSTEM_SERVICE)
        )
        self.assertEqual(
            (0, str(self.target), True),
            (code, out.splitlines()[0], (self.target / "infinito.yml").is_file()),
        )

    def test_an_invalid_manifest_exits_2_with_one_line_per_error(self):
        manifest = data(SYSTEM_SERVICE)
        del manifest["license"]
        code, _out, err = self._run(
            ["render", "--target", str(self.target)], json.dumps(manifest)
        )
        self.assertEqual(
            (2, 1, False), (code, len(err.splitlines()), self.target.exists())
        )
