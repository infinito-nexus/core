from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.cache.hosts import role_dirs
from utils.models.schema import role_problems


def _offenders(roots: list[Path]) -> list[str]:
    return [line for role in roots for line in role_problems(role)]


class TestModelsSchema(unittest.TestCase):
    def test_every_manifest_keeps_the_schema(self) -> None:
        offenders = _offenders(role_dirs())
        self.assertFalse(
            offenders,
            "meta/models.yml entries breaking the schema:\n"
            + "\n".join(f"  - {line}" for line in offenders),
        )

    def test_negative_control_reports_kind_purpose_key_and_family(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / "svc-broken" / "meta"
            meta.mkdir(parents=True)
            (meta / "models.yml").write_text(
                "torrent:\n  kind: torrent\n"
                "dreamer:\n  kind: argos\n  purpose: dream\n  version: 1.0.0\n"
                "  requires: {}\n  rank: {dream: 1}\n"
                "coloured:\n  kind: argos\n  purpose: translate\n  version: 1.0.0\n"
                "  requires: {}\n  rank: {translate: 1}\n  colour: red\n"
                "orphan:\n  kind: remote\n  purpose: chat\n  version: 1.0.0\n"
                "  requires: {}\n  rank: {chat: 1}\n  provider: openai\n"
                "  model: openai/fixture\n",
                encoding="utf-8",
            )
            offenders = _offenders([meta.parent])
        for needle in (
            "svc-broken/torrent: kind 'torrent'",
            "svc-broken/dreamer: purpose 'dream'",
            "svc-broken/coloured: key 'colour'",
            "svc-broken/orphan: a remote model declares no family",
        ):
            with self.subTest(needle=needle):
                self.assertTrue(any(needle in line for line in offenders), offenders)


if __name__ == "__main__":
    unittest.main()
