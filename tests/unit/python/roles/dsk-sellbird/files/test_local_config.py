from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import stat
import tempfile
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/dsk-sellbird/files/python/local_config.py"
URL = "https://n8n.example.test/webhook/sellbird/optout/espocrm"
BEARER = "b" * 64
TRAINING = {
    "icp": {"industries": ["saas"], "titles": ["CTO"]},
    "voice": {"tone": "plain", "examples": ["Hi Ada"]},
    "compliance": {"do_not_contact": ["old@example.org"], "footer": "Unsubscribe"},
}
MANAGED = {
    "channels": {"email": {"enabled": False, "require_approval": True}},
    "compliance": {"precleared": {"enabled": False}},
}


def _load():
    spec = importlib.util.spec_from_file_location("sellbird_local_config", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


local_config = _load()


class _Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _Home(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = self.home / "sellbird.yaml"
        self.local = self.home / "sellbird.local.yaml"

    def _write(self, path: Path, data: dict) -> None:
        local_config.write(path, data)

    def _read(self, path: Path) -> dict:
        return local_config.read(path)

    def _optout(self, urlopen) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            unittest.mock.patch.object(local_config.urllib.request, "urlopen", urlopen),
            unittest.mock.patch.dict(os.environ, {"SELLBIRD_BRIDGE_BEARER": BEARER}),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = local_config.main(
                ["local_config.py", "optout", str(self.base), str(self.local), URL]
            )
        return code, stdout.getvalue(), stderr.getvalue()


class TestOptOut(_Home):
    def test_the_pull_changes_only_do_not_contact_and_keeps_training_keys(self) -> None:
        self._write(self.local, TRAINING)
        answer = {"addresses": ["Ada@Example.org"], "domains": ["spam.test"]}
        code, _, _ = self._optout(
            lambda *_args, **_kwargs: _Answer(json.dumps(answer).encode())
        )
        self.assertEqual(code, 0)
        after = self._read(self.local)
        self.assertEqual(
            after["compliance"]["do_not_contact"], ["ada@example.org", "spam.test"]
        )
        self.assertEqual(
            {
                **after,
                "compliance": {
                    **after["compliance"],
                    "do_not_contact": TRAINING["compliance"]["do_not_contact"],
                },
            },
            TRAINING,
        )
        self.assertEqual(stat.S_IMODE(self.local.stat().st_mode), 0o600)

    def test_the_first_pull_seeds_the_local_file_from_sellbird_yaml(self) -> None:
        self._write(self.base, TRAINING)
        self._optout(
            lambda *_args, **_kwargs: _Answer(b'{"addresses": [], "domains": []}')
        )
        self.assertEqual(self._read(self.local)["icp"], TRAINING["icp"])
        self.assertEqual(self._read(self.base), TRAINING)

    def test_a_failed_pull_keeps_the_list_and_logs_the_status_without_the_bearer(
        self,
    ) -> None:
        self._write(self.local, TRAINING)
        inode = self.local.stat().st_ino

        def refuse(*_args, **_kwargs):
            raise urllib.error.HTTPError(URL, 401, "Unauthorized", None, None)

        code, stdout, stderr = self._optout(refuse)
        self.assertEqual(code, 1)
        self.assertEqual(self.local.stat().st_ino, inode)
        self.assertEqual(self._read(self.local), TRAINING)
        self.assertIn("HTTP 401", stderr)
        self.assertNotIn(BEARER, stdout + stderr)

    def test_a_malformed_answer_keeps_the_list(self) -> None:
        self._write(self.local, TRAINING)
        code, _, _ = self._optout(
            lambda *_args, **_kwargs: _Answer(b'{"addresses": []}')
        )
        self.assertEqual(code, 1)
        self.assertEqual(self._read(self.local), TRAINING)

    def test_a_plain_http_url_is_refused_before_the_bearer_leaves(self) -> None:
        urlopen = unittest.mock.Mock()
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            unittest.mock.patch.object(local_config.urllib.request, "urlopen", urlopen),
            unittest.mock.patch.dict(os.environ, {"SELLBIRD_BRIDGE_BEARER": BEARER}),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = local_config.main(
                [
                    "local_config.py",
                    "optout",
                    str(self.base),
                    str(self.local),
                    "http://n8n.example.test/x",
                ]
            )
        self.assertEqual(code, 1)
        urlopen.assert_not_called()


class TestManaged(_Home):
    def test_managed_keys_land_in_both_files_and_other_keys_stay(self) -> None:
        self._write(
            self.base,
            {
                **TRAINING,
                "channels": {"email": {"enabled": True, "from": "me@example.org"}},
            },
        )
        self._write(self.local, TRAINING)
        self.assertTrue(local_config.apply_managed(self.base, self.local, MANAGED))
        for path in (self.base, self.local):
            with self.subTest(path=path.name):
                data = self._read(path)
                self.assertIs(data["channels"]["email"]["enabled"], False)
                self.assertIs(data["compliance"]["precleared"]["enabled"], False)
                self.assertEqual(
                    data["compliance"]["do_not_contact"],
                    TRAINING["compliance"]["do_not_contact"],
                )
                self.assertEqual(data["icp"], TRAINING["icp"])
        self.assertEqual(
            self._read(self.base)["channels"]["email"]["from"], "me@example.org"
        )

    def test_a_missing_local_file_is_not_created_and_a_rerun_is_unchanged(self) -> None:
        self.assertTrue(local_config.apply_managed(self.base, self.local, MANAGED))
        self.assertFalse(self.local.exists())
        self.assertFalse(local_config.apply_managed(self.base, self.local, MANAGED))


if __name__ == "__main__":
    unittest.main()
