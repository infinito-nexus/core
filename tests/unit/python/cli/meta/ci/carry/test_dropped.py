# covers: roles/**
from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from cli.meta.ci.carry.dropped import DEVICES, applications_of, dropped, main

KNOWN = ("svc-db-redis", "svc-ai-ollama", "web-app-weblate", "web-app-mediawiki")


def _inventory(tree: Path, *groups: str) -> None:
    tree.mkdir(parents=True)
    children = "".join(
        f"    {group}:\n      hosts:\n        localhost: {{}}\n" for group in groups
    )
    (tree / DEVICES).write_text(f"all:\n  children:\n{children}", encoding="utf-8")


def _printed(*argv: str) -> list[str]:
    out = io.StringIO()
    with redirect_stdout(out):
        main(list(argv))
    return out.getvalue().split()


class TestDropped(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name) / "github-0"

    def test_every_round_counts_and_only_known_applications_do(self) -> None:
        _inventory(self.base, "svc-db-redis", "web-app-retired")
        _inventory(self.base.with_name("github-0-1"), "web-app-weblate")
        self.assertEqual(
            applications_of(self.base, KNOWN), {"svc-db-redis", "web-app-weblate"}
        )

    def test_what_the_upgrade_still_deploys_stays(self) -> None:
        self.assertEqual(
            dropped(["svc-db-redis", "web-app-weblate"], ["svc-db-redis"]),
            ["web-app-weblate"],
        )

    def test_a_renamed_application_keeps_the_data_of_its_entity(self) -> None:
        self.assertEqual(dropped(["web-svc-weblate"], ["web-app-weblate"]), [])

    def test_the_command_names_what_the_baseline_alone_deployed(self) -> None:
        _inventory(self.base, "svc-db-redis", "svc-ai-ollama", "web-app-mediawiki")
        baseline = _printed(str(self.base))
        (self.base / DEVICES).unlink()
        self.base.rmdir()
        _inventory(self.base, "svc-db-redis", "web-app-mediawiki")
        self.assertEqual(
            _printed(str(self.base), "--baseline", " ".join(baseline)),
            ["svc-ai-ollama"],
        )

    def test_an_inventory_without_applications_fails_instead_of_dropping_all(
        self,
    ) -> None:
        self.base.mkdir()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as failed:
            main([str(self.base), "--baseline", "svc-db-redis"])
        self.assertNotEqual(failed.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
