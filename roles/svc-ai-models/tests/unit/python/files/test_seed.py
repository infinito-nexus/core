# covers: roles/svc-ai-models/files/python/seed.py roles/svc-ai-models/library/artefact_store.py
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/svc-ai-models"
KEPT, OLD = "a" * 64, "b" * 64

with patch.object(sys, "path", [str(ROLE / "library"), *sys.path]):
    spec = importlib.util.spec_from_file_location("seed", ROLE / "files/python/seed.py")
    seed = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed)


class TestPrune(unittest.TestCase):
    def test_only_what_the_store_wrote_and_nobody_reads_goes(self) -> None:
        foreign = ["models", f".{KEPT}", f"{OLD}.txt"]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in (KEPT, OLD, f".{KEPT}.part", *foreign):
                (root / name).touch()
            seed.prune(root, {KEPT})
            left = {entry.name for entry in root.iterdir()}
        self.assertEqual({KEPT, *foreign}, left)


if __name__ == "__main__":
    unittest.main()
