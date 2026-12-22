from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from utils.models.schema import (
    artefact_source,
    binding,
    binding_problems,
    entry_problems,
    load,
    model_of,
    models,
    registry_key,
    role_problems,
)

DIGEST = "sha256:" + "a" * 64
COMMIT = "b" * 40
REMOTE = {
    "kind": "remote",
    "purpose": "chat",
    "version": "5.4.0",
    "requires": {},
    "rank": {"chat": 1},
    "provider": "openai",
    "family": "gpt-5",
    "model": "openai/fixture-mini",
    "alias": "openai/fixture-mini",
}
HUB_MODEL = {
    "kind": "huggingface",
    "purpose": "chat",
    "version": "3.2.0",
    "requires": {"arch": ["amd64", "arm64"], "accel": ["cpu"]},
    "rank": {"chat": 2},
    "repo": "org/fixture-GGUF",
    "alias": "fixture:1b",
    "context": 4096,
    "serve": {"name": "fixture-1b", "file": "fixture.gguf", "quant": "q4_0"},
}
OLLAMA_MODEL = {
    "kind": "ollama",
    "purpose": "chat",
    "version": "3.0.0",
    "requires": {"arch": ["arm64"], "ram_mb": 1024, "accel": ["cpu"]},
    "rank": {"chat": 1},
    "tag": "fixture:1b",
    "digest": DIGEST,
}
ARGOS_MODEL = {
    "kind": "argos",
    "purpose": "translate",
    "version": "1.0.0",
    "requires": {},
    "rank": {"translate": 1},
}
HUB_URL = f"https://huggingface.co/org/fixture-GGUF/resolve/{COMMIT}/fixture.gguf"
ARGOS_URL = "https://argos-net.com/v1/translate-en_de-1_3.argosmodel"
RELEASE_URL = "https://github.com/Owner/Tool/releases/download/v0.0.1/en.onnx"


def _write(root: Path, role: str, text: str) -> Path:
    meta = root / role / "meta"
    meta.mkdir(parents=True)
    (meta / "models.yml").write_text(text, encoding="utf-8")
    return root / role


class TestEntryProblems(unittest.TestCase):
    def test_every_kind_passes_with_its_keys(self) -> None:
        for entry in (REMOTE, HUB_MODEL, OLLAMA_MODEL, ARGOS_MODEL):
            with self.subTest(kind=entry["kind"]):
                self.assertEqual(entry_problems("fixture", entry), [])

    def test_a_mock_needs_a_response_instead_of_a_model(self) -> None:
        mock = {**REMOTE, "provider": "mock", "family": "mock", "model": ""}
        self.assertTrue(any("no response" in p for p in entry_problems("m", mock)))
        self.assertEqual(entry_problems("m", {**mock, "response": "pong"}), [])

    def test_breaches_are_named(self) -> None:
        cases = {
            "kind": ({**REMOTE, "kind": "torrent"}, "kind 'torrent'"),
            "purpose": ({**REMOTE, "purpose": "dream"}, "purpose 'dream'"),
            "key": ({**REMOTE, "colour": "red"}, "key 'colour'"),
            "family": ({k: v for k, v in REMOTE.items() if k != "family"}, "no family"),
            "model": ({**REMOTE, "model": ""}, "declares no model"),
            "version": ({**REMOTE, "version": "5.4"}, "MAJOR.MINOR.PATCH"),
            "digest": ({**OLLAMA_MODEL, "digest": "latest"}, "digest is not"),
            "repo": ({**HUB_MODEL, "repo": "fixture"}, "<owner>/<repo>"),
            "rank": ({**REMOTE, "rank": {"embed": 1}}, "own purpose"),
            "arch": ({**HUB_MODEL, "requires": {"arch": ["sparc"]}}, "requires.arch"),
            "ram": ({**OLLAMA_MODEL, "requires": {"ram_mb": "1g"}}, "ram_mb"),
            "date": ({**REMOTE, "deprecates": "soon"}, "YYYY-MM-DD"),
            "serve": ({**HUB_MODEL, "serve": {"gpu_layers": 9}}, "'gpu_layers'"),
            "missing": (
                {k: v for k, v in REMOTE.items() if k != "version"},
                "version is missing",
            ),
        }
        for name, (entry, needle) in cases.items():
            with self.subTest(case=name):
                found = entry_problems("fixture", entry)
                self.assertTrue(any(needle in p for p in found), found)

    def test_a_key_outside_the_charset_and_a_list_entry_are_refused(self) -> None:
        self.assertTrue(entry_problems("Bad Key", REMOTE))
        self.assertTrue(entry_problems("fixture", [REMOTE]))


class TestLoad(unittest.TestCase):
    def test_a_manifest_loads_in_declaration_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            role = _write(
                Path(tmp),
                "svc-fixture",
                "zeta:\n  kind: argos\n  purpose: translate\n  version: 1.0.0\n"
                "  requires: {}\n  rank: {translate: 1}\n"
                "alpha:\n  kind: remote\n  purpose: chat\n  version: 1.0.0\n"
                "  requires: {}\n  rank: {chat: 1}\n  provider: mock\n"
                "  family: mock\n  response: pong\n  deprecates: 2026-11-30\n",
            )
            loaded = load(role)
        self.assertEqual([m.key for m in loaded], ["zeta", "alpha"])
        self.assertEqual(loaded[1].deprecates, date(2026, 11, 30))
        self.assertEqual({m.role for m in loaded}, {"svc-fixture"})

    def test_a_broken_manifest_raises_naming_role_and_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            role = _write(Path(tmp), "svc-broken", "only:\n  kind: torrent\n")
            self.assertIn("svc-broken/only", role_problems(role)[0])
            with self.assertRaisesRegex(ValueError, "svc-broken/only"):
                load(role)

    def test_models_walks_every_role_and_skips_roles_without_a_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            roles = Path(tmp) / "roles"
            _write(
                roles,
                "svc-a",
                "a:\n  kind: argos\n  purpose: translate\n  version: 1.0.0\n"
                "  requires: {}\n  rank: {translate: 1}\n",
            )
            (roles / "svc-b").mkdir()
            with patch("utils.cache.hosts.ROLES_DIR", roles):
                found = models()
        self.assertEqual([(m.role, m.key) for m in found], [("svc-a", "a")])

    def test_a_hugging_face_family_defaults_to_its_repository(self) -> None:
        self.assertEqual(model_of("m", HUB_MODEL).family, HUB_MODEL["repo"])


class TestBinding(unittest.TestCase):
    def test_sources_are_read_from_the_url(self) -> None:
        self.assertEqual(artefact_source(HUB_URL), ("huggingface", "org/fixture-GGUF"))
        self.assertEqual(
            artefact_source(f"https://huggingface.co/datasets/o/r/resolve/{COMMIT}/f"),
            ("huggingface", "datasets/o/r"),
        )
        self.assertEqual(artefact_source(RELEASE_URL), ("github_release", "Owner/Tool"))
        self.assertEqual(artefact_source(ARGOS_URL), ("argos", ""))
        self.assertEqual(artefact_source("https://example.org/f.bin"), ("", ""))

    def test_each_artefact_binds_to_the_model_of_its_repository(self) -> None:
        listed = [model_of("hub", HUB_MODEL), model_of("argos", ARGOS_MODEL)]
        self.assertEqual(
            binding(listed, {"file": HUB_URL, "pack": ARGOS_URL}),
            {"file": ["hub"], "pack": ["argos"]},
        )
        self.assertEqual(
            binding_problems("svc", listed, {"file": HUB_URL, "pack": ARGOS_URL}), []
        )

    def test_an_unbound_and_a_doubly_bound_artefact_are_reported(self) -> None:
        twin = model_of("twin", HUB_MODEL)
        found = binding_problems(
            "svc",
            [model_of("hub", HUB_MODEL), twin],
            {"file": HUB_URL, "lost": RELEASE_URL},
        )
        self.assertTrue(any("svc/file: binds to 2 models" in line for line in found))
        self.assertTrue(any("svc/lost: binds to 0 models" in line for line in found))

    def test_a_file_model_without_an_artefact_is_reported_and_a_remote_is_not(
        self,
    ) -> None:
        found = binding_problems(
            "svc", [model_of("hub", HUB_MODEL), model_of("api", REMOTE)], {}
        )
        self.assertEqual(found, ["svc/hub: a huggingface model no artefact binds to"])


class TestRegistryKey(unittest.TestCase):
    def test_the_upstream_key_per_kind(self) -> None:
        router = {**REMOTE, "provider": "openrouter", "model": "openai/openrouter/auto"}
        cases = [
            (REMOTE, "fixture-mini"),
            (router, "openrouter/auto"),
            ({**REMOTE, "model": "bare-id"}, "bare-id"),
            (HUB_MODEL, HUB_MODEL["repo"]),
            (OLLAMA_MODEL, OLLAMA_MODEL["tag"]),
            (ARGOS_MODEL, "argos"),
        ]
        for entry, expected in cases:
            with self.subTest(entry=entry.get("model") or entry["kind"]):
                self.assertEqual(registry_key(model_of("m", entry)), expected)


if __name__ == "__main__":
    unittest.main()
