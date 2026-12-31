# covers: group_vars/all/08_networks.yml roles/** templates/roles/licenses/** templates/roles/repository/** templates/roles/skeleton/**
from __future__ import annotations

import contextlib
import io
import unittest
import unittest.mock as mock

from cli.contributing.role.audit import __main__ as cli
from cli.contributing.role.repository.pin import PIN_FILE
from cli.contributing.role.repository.render import (
    LICENSE_FILE,
    ROLES_DIR,
    repository_name,
)
from tests.unit.python.cli.contributing.role.repository._fixtures import (
    APPLICATION,
    RepositoryCase,
    manifest,
)


class TestAuditCli(RepositoryCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.parsed = manifest(APPLICATION)
        self.target = self.target.parent / repository_name(self.parsed.role)
        self.tree = self.target.parent / "core"
        (self.tree / ROLES_DIR).mkdir(parents=True)

    def run_cli(self, *argv: str) -> tuple[int, list[str]]:
        out = io.StringIO()
        with (
            mock.patch.object(cli, "PROJECT_ROOT", self.tree),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return cli.main(list(argv)), out.getvalue().splitlines()

    def test_a_clean_repository_exits_zero(self):
        root = self.render(self.parsed)
        self.assertEqual(0, self.run_cli(str(root))[0])

    def test_one_line_per_finding_and_exit_one(self):
        root = self.render(self.parsed)
        (root / LICENSE_FILE).unlink()
        (root / PIN_FILE).unlink()
        code, lines = self.run_cli(str(root))
        self.assertEqual((1, 2), (code, len(lines)))

    def test_a_missing_path_is_a_usage_error(self):
        self.assertEqual(2, self.run_cli(str(self.target))[0])


if __name__ == "__main__":
    unittest.main()
