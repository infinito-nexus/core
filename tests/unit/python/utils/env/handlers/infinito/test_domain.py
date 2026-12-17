# covers: default.env
"""Unit tests for :mod:`utils.env.handlers.infinito.domain`."""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.domains.default_primary import default_domain_primary
from utils.env.context import BuildContext, EnvBuilder
from utils.env.handlers.infinito import domain as handler

DOMAIN = default_domain_primary()
DNS_DOMAIN = DOMAIN.split(".", maxsplit=1)[1]


def _apply(
    repo_root: Path, *, on_gha: bool = False, on_act: bool = False
) -> str | None:
    ctx = BuildContext(
        static={},
        static_comments={},
        repo_root=repo_root,
        on_gha=on_gha,
        on_act=on_act,
    )
    eb = EnvBuilder()
    eb.set("INFINITO_DNS_DOMAIN", DNS_DOMAIN)
    handler.apply(eb, ctx)
    return eb.values.get(handler.KEY)


class TestDomain(unittest.TestCase):
    def test_directory_without_git_is_main(self) -> None:
        with TemporaryDirectory() as td:
            self.assertEqual(_apply(Path(td)), DOMAIN)

    def test_worktree_with_unreachable_git_directory_keeps_the_default(
        self,
    ) -> None:
        with TemporaryDirectory() as td:
            checkout = Path(td)
            (checkout / ".git").write_text(
                "gitdir: /host/only/.git/worktrees/x\n", encoding="utf-8"
            )
            stderr = io.StringIO()

            with redirect_stderr(stderr):
                self.assertIsNone(_apply(checkout))

        self.assertIn("not reachable", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
