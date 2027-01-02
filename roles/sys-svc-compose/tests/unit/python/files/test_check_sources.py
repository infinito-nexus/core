from __future__ import annotations

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

_SPEC = importlib.util.spec_from_file_location(
    "check_sources",
    PROJECT_ROOT
    / "roles"
    / "sys-svc-compose"
    / "files"
    / "python"
    / "check_sources.py",
)
check_sources = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check_sources)
PLANTED = "Pl4nted-Horse-Battery"


class TestCheckSources(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "full.conf").write_text(f"password={PLANTED}\n")
        (self.dir / "empty.conf").write_text("")
        (self.dir / "blank.conf").write_text(" \n\t\n")

    def _check(self, *documents: object) -> tuple[int, list[str]]:
        """
        Args:
            documents: the content of each compose file; None names a file that
                does not exist.

        Returns:
            The exit code and the lines the operator reads.
        """
        args = []
        for number, document in enumerate(documents):
            path = self.dir / f"compose.{number}.yml"
            if document is not None:
                dump_yaml(path, document)
            args += ["-f", str(path)]
        said, printed = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(said), contextlib.redirect_stdout(printed):
            code = check_sources.main(
                ["--role", "web-app-demo", "--chdir", str(self.dir), *args]
            )
        self.assertNotIn(PLANTED, said.getvalue() + printed.getvalue())
        return code, said.getvalue().splitlines()

    def _config(self, source: str, mount: object) -> dict:
        return {
            "services": {"web": {"configs": [mount]}, "worker": None},
            "configs": {"settings": {"file": source}},
        }

    def test_a_source_with_content_passes(self) -> None:
        self.assertEqual(
            self._check(self._config(str(self.dir / "full.conf"), "settings")),
            (0, []),
        )

    def test_a_source_without_content_names_role_service_and_file(self) -> None:
        for name, problem in (
            ("gone.conf", "is missing"),
            (".", "is missing"),
            ("empty.conf", "is empty"),
            ("blank.conf", "is empty"),
        ):
            with self.subTest(source=name):
                source = self.dir / name
                named = f"role web-app-demo, service web: the file {source}"
                self.assertEqual(
                    self._check(self._config(str(source), "settings")),
                    (1, [f"{named} of the config 'settings' {problem}"]),
                )

    def test_a_relative_source_starts_at_the_project_directory(self) -> None:
        self.assertEqual(self._check(self._config("./full.conf", "settings")), (0, []))
        self.assertEqual(self._check(self._config("./empty.conf", "settings"))[0], 1)

    def test_every_service_of_a_secret_is_named_once(self) -> None:
        mount = {"source": "token", "target": "/run/secrets/token"}
        code, lines = self._check(
            {
                "services": {
                    "web": {"secrets": [mount, "token"]},
                    "worker": {"secrets": ["other", mount]},
                    "cache": {"secrets": ["other"]},
                },
                "secrets": {"token": {"file": str(self.dir / "empty.conf")}},
            }
        )
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1)
        self.assertIn("service web, worker: ", lines[0])
        self.assertIn("of the secret 'token' is empty", lines[0])

    def test_a_source_no_service_mounts_does_not_stop_the_deploy(self) -> None:
        document = self._config(str(self.dir / "gone.conf"), "another")
        self.assertEqual(self._check(document), (0, []))

    def test_an_override_file_wins_over_the_base(self) -> None:
        base = self._config(str(self.dir / "empty.conf"), "settings")
        fixed = {"configs": {"settings": {"file": str(self.dir / "full.conf")}}}
        self.assertEqual(self._check(base, fixed), (0, []))
        code, lines = self._check(fixed, base)
        self.assertEqual(code, 1)
        self.assertIn("service web: ", lines[0])

    def test_a_file_that_cannot_be_parsed_is_left_to_the_engine(self) -> None:
        broken = self.dir / "broken.yml"
        broken.write_text(f"web:\n  DB_PASSWORD: {PLANTED}: x\n")
        base = self._config(str(self.dir / "empty.conf"), "settings")
        dump_yaml(self.dir / "base.yml", base)
        files = [broken, self.dir / "base.yml"]
        (line,) = check_sources.findings("web-app-demo", files, self.dir)
        self.assertIn("service web: ", line)

    def test_an_entry_without_a_source_file_is_left_alone(self) -> None:
        self.assertEqual(
            self._check(
                {
                    "services": {"web": {"configs": ["kept", "inline", "bare"]}},
                    "configs": {
                        "kept": {"external": True},
                        "inline": {"content": ""},
                        "bare": None,
                    },
                },
                None,
                [],
            ),
            (0, []),
        )


if __name__ == "__main__":
    unittest.main()
