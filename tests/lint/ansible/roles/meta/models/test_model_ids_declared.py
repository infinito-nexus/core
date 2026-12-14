from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import iter_project_files
from utils.models.checks import (
    SCANNED_DIRS,
    SCANNED_SUFFIXES,
    id_offenders,
    identifiers,
)
from utils.models.schema import models
from utils.roles.mapping import ROLE_FILE_META_MODELS

from . import PROJECT_ROOT


def _scanned() -> list[Path]:
    prefixes = tuple(f"{PROJECT_ROOT / name}{os.sep}" for name in SCANNED_DIRS)
    return [
        Path(path)
        for path in iter_project_files(extensions=SCANNED_SUFFIXES)
        if path.startswith(prefixes)
    ]


class TestModelIdsDeclared(unittest.TestCase):
    def test_model_ids_live_only_in_manifests(self) -> None:
        offenders = id_offenders(_scanned(), identifiers(models()), PROJECT_ROOT)
        self.assertFalse(
            offenders,
            "model identifiers outside meta/models.yml; read them through "
            "lookup('config', <role>, 'models.<key>.<field>') or mark the line "
            "'# nocheck: model-id <reason>':\n"
            + "\n".join(f"  - {line}" for line in offenders),
        )

    def test_negative_control_flags_ids_and_honours_a_reasoned_marker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "roles" / "svc-a" / ROLE_FILE_META_MODELS
            manifest.parent.mkdir(parents=True)
            vars_file = root / "roles" / "svc-a" / "vars.yml"
            vars_file.write_text(
                "A: org/fixture-GGUF\n"
                "B: org/fixture-GGUF # nocheck: model-id the probe pins it on purpose\n"
                "C: org/fixture-GGUF # nocheck: model-id\n"
                "D: https://huggingface.co/org/fixture-GGUF/resolve/x/f.gguf\n"
                "E: org/fixture-GGUF-v2\n",
                encoding="utf-8",
            )
            manifest.write_text("m:\n  repo: org/fixture-GGUF\n", encoding="utf-8")
            offenders = id_offenders([vars_file, manifest], {"org/fixture-GGUF"}, root)
        self.assertEqual(
            offenders,
            [
                "roles/svc-a/vars.yml:1: org/fixture-GGUF",
                "roles/svc-a/vars.yml:3: org/fixture-GGUF",
            ],
        )


if __name__ == "__main__":
    unittest.main()
