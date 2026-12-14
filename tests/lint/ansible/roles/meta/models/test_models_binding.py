from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.models.checks import binding_breaches

COMMIT = "f" * 40
NETWORKS = (
    "cache:\n"
    "  repos:\n"
    "    raw-huggingface:\n"
    "      flavor: raw\n"
    "      upstream: https://huggingface.co/\n"
    "  hosts:\n"
    "    huggingface.co:\n"
    "      repo: raw-huggingface\n"
    "  artefacts:\n"
    "    stray-file:\n"
    f"      url: https://huggingface.co/org/stray/resolve/{COMMIT}/w.bin\n"
    f'      revision: "{COMMIT}"\n'
    f'      sha256: "{"0" * 64}"\n'
    '      bytes: "1"\n'
)
MODELS = (
    "lonely:\n  kind: huggingface\n  purpose: embed\n  version: 1.0.0\n"
    "  requires: {}\n  rank: {embed: 1}\n  repo: org/lonely\n"
)


class TestModelsBinding(unittest.TestCase):
    def test_every_artefact_binds_to_exactly_one_model(self) -> None:
        offenders = binding_breaches()
        self.assertFalse(
            offenders,
            "cache.artefacts entries and file models that do not bind one to one:\n"
            + "\n".join(f"  - {line}" for line in offenders),
        )

    def test_negative_control_reports_an_unbound_artefact_and_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / "roles" / "svc-fixture" / "meta"
            meta.mkdir(parents=True)
            (meta / "networks.yml").write_text(NETWORKS, encoding="utf-8")
            (meta / "models.yml").write_text(MODELS, encoding="utf-8")
            with patch("utils.cache.hosts.ROLES_DIR", Path(tmp) / "roles"):
                offenders = binding_breaches()
        self.assertEqual(
            offenders,
            [
                "svc-fixture/stray-file: binds to 0 models, not exactly one",
                "svc-fixture/lonely: a huggingface model no artefact binds to",
            ],
        )


if __name__ == "__main__":
    unittest.main()
