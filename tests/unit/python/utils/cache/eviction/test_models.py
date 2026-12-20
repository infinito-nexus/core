# covers: cli/meta/cache/evict/__main__.py tests/unit/python/utils/cache/eviction/_helpers.py utils/cache/artefacts.py utils/cache/evict.py utils/cache/eviction/units.py
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.meta.cache.evict import __main__ as evict_cli
from utils.cache import evict
from utils.cache.artefacts import Artefact
from utils.cache.evict import CACHES, FLOOR_KEY, Usage, measure
from utils.cache.eviction.units import model_units

from ._helpers import AMPLE, DAY, FREE, NOW, _file, _run, _settings, _size


class TestModels(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.models = self.root / "models"
        self.models.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_model_package_goes_whole_or_not_at_all(self) -> None:
        used = self.models / "libretranslate" / "translate-en_de-1_9"
        _file(used / "model" / "model.bin", 40)
        _file(used / "metadata.json", 2)
        idle = self.models / "libretranslate" / "translate-en_fr-1_9"
        _file(idle / "model" / "model.bin", 40)
        _file(idle / "metadata.json", 40)
        code, _ = _run(_settings(self.root, AMPLE, AMPLE, 0), FREE, False, None)
        self.assertEqual(code, 0)
        self.assertEqual(
            [
                (used / "model" / "model.bin").exists(),
                idle.exists(),
                (self.models / "libretranslate").is_dir(),
            ],
            [True, False, True],
        )

    def test_the_least_recently_used_model_goes_first_above_the_cap(self) -> None:
        old = self.models / "libretranslate" / "old"
        _file(old / "model.bin", 3)
        new = self.models / "libretranslate" / "new"
        _file(new / "model.bin", 1)
        cap = measure(self.models).used - _size(old)
        _run(_settings(self.root, AMPLE, cap, 0), FREE, False, None)
        self.assertEqual([old.exists(), new.exists()], [False, True])
        self.assertLessEqual(measure(self.models).used, cap)

    def test_an_ollama_model_keeps_the_blobs_another_model_uses(self) -> None:
        ollama = self.models / "ollama"
        common = _file(ollama / "blobs" / "sha256-common", 40)
        own = _file(ollama / "blobs" / "sha256-own", 40)
        alone = _file(ollama / "blobs" / "sha256-alone", 40)
        manifests = ollama / "manifests" / "registry.ollama.ai" / "library"
        for name, digests, days in (
            ("idle", ["sha256:common", "sha256:own"], 40),
            ("used", ["sha256:common"], 1),
            ("gone", ["sha256:alone"], 40),
        ):
            manifest = manifests / name / "latest"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(
                json.dumps(
                    {
                        "config": {"digest": digests[0]},
                        "layers": [{"digest": d} for d in digests],
                    }
                )
            )
            os.utime(manifest, (NOW - days * DAY, NOW - days * DAY))
        units = model_units(self.models, False)
        self.assertTrue(all(len(unit.paths) >= 2 for unit in units))
        _run(_settings(self.root, AMPLE, AMPLE, 0), FREE, False, None)
        self.assertEqual(
            [common.exists(), own.exists(), (manifests / "used" / "latest").exists()],
            [True, True, True],
        )
        self.assertEqual(
            [alone.exists(), (manifests / "gone" / "latest").exists()], [False, False]
        )

    def test_no_model_goes_while_a_tools_service_may_run(self) -> None:
        idle = self.models / "libretranslate" / "idle"
        _file(idle / "model.bin", 40)
        for answer in (True, None):
            code, report = _run(_settings(self.root, AMPLE, 0, 0), FREE, answer, None)
            self.assertEqual(code, 0)
            self.assertTrue(idle.exists())
            self.assertIn("skipped", report)


class TestDeclaredArtefacts(unittest.TestCase):
    DIGEST = "a" * 64
    STALE = "b" * 64

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.models = self.root / "models"
        self.models.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_declared_artefact_stays_however_idle_and_above_the_cap(self) -> None:
        kept = _file(self.models / self.DIGEST, 400)
        stale = _file(self.models / self.STALE, 400)
        model = _file(self.models / "libretranslate" / "idle" / "model.bin", 400)
        code, _ = _run(
            _settings(self.root, AMPLE, 0, 0),
            FREE,
            False,
            None,
            frozenset({self.DIGEST}),
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            [kept.exists(), stale.exists(), model.exists()], [True, False, False]
        )

    def test_only_a_store_entry_named_by_the_digest_is_kept(self) -> None:
        nested = _file(self.models / "libretranslate" / self.DIGEST, 400)
        _run(
            _settings(self.root, AMPLE, 0, 0),
            FREE,
            False,
            None,
            frozenset({self.DIGEST}),
        )
        self.assertFalse(nested.exists())

    def test_unknown_declarations_skip_the_models_and_say_so(self) -> None:
        stored = _file(self.models / self.DIGEST, 400)
        code, report = _run(_settings(self.root, AMPLE, 0, 0), FREE, False, None, None)
        self.assertEqual(code, 0)
        self.assertTrue(stored.exists())
        self.assertIn("skipped, the declared artefacts are unknown", report)

    def test_the_cli_keeps_what_the_checkout_and_the_pin_declare(self) -> None:
        own = Artefact("own", "https://h/f", "c" * 40, self.DIGEST, "1", "role")
        with patch.object(evict_cli, "artefacts", return_value=[own]):
            for pinned, expected in (
                (frozenset({self.STALE}), frozenset({self.DIGEST, self.STALE})),
                (frozenset(), frozenset({self.DIGEST})),
                (None, None),
            ):
                with (
                    self.subTest(pinned=pinned),
                    patch.object(evict_cli.pin, "pinned_digests", return_value=pinned),
                ):
                    self.assertEqual(evict_cli.declared_digests(), expected)


class TestDiskFloor(unittest.TestCase):
    def test_a_floor_violation_refuses_before_evicting_and_names_every_cap(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stale = _file(root / "shared" / "pip" / "stale.whl", 40)
            settings = _settings(root, 10 * 2**30, 30 * 2**30, 15 * 2**30)
            code, report = _run(settings, 2**30, False, None)
            self.assertEqual(code, 1)
            self.assertTrue(stale.exists())
            for spec in CACHES:
                self.assertIn(spec.cap_key, report)
            self.assertIn(FLOOR_KEY, report)

    def test_the_eviction_passes_when_the_caps_leave_the_floor_free(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stale = _file(root / "shared" / "pip" / "stale.whl", 40)
            settings = _settings(root, 10 * 2**30, 30 * 2**30, 15 * 2**30)
            code, report = _run(settings, 56 * 2**30, False, None)
            self.assertEqual(code, 0, report)
            self.assertFalse(stale.exists())

    def test_the_floor_counts_free_plus_used_minus_the_caps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _settings(Path(tmp), 10, 20, 15)
            measured = {spec.name: Usage(used=0, complete=True) for spec in CACHES}
            measured["shared"] = Usage(used=5, complete=True)
            self.assertEqual(evict.floor_violation(settings, measured, 40), [])
            self.assertNotEqual(evict.floor_violation(settings, measured, 39), [])


if __name__ == "__main__":
    unittest.main()
