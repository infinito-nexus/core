from __future__ import annotations

import unittest

from ansible.errors import AnsibleFilterError

from plugins.filter.litellm.ai_models import (
    ai_models,
    declared_local_models,
)
from plugins.filter.litellm.local_model import PIN_KEYS, local_model_refusal

COMMIT = "c" * 40
SHA = "d" * 64
URL = f"https://huggingface.co/org/small-GGUF/resolve/{COMMIT}/small-q4_0.gguf"
ARTEFACTS = {
    "small-file": {
        "name": "small-file",
        "upstream": URL,
        "url": URL,
        "revision": COMMIT,
        "sha256": SHA,
        "bytes": 800 * 1024**2,
    }
}
REMOTE = {
    "kind": "remote",
    "purpose": "chat",
    "provider": "openai",
    "family": "fixture",
    "model": "openai/fixture",
    "alias": "openai/fixture",
    "version": "1.0.0",
    "requires": {},
    "rank": {"chat": 1},
}
SMALL = {
    "kind": "huggingface",
    "purpose": "chat",
    "repo": "org/small-GGUF",
    "alias": "small:1b",
    "context": 4096,
    "requires": {"arch": ["amd64", "arm64"]},
    "rank": {"chat": 1},
    "serve": {"name": "small-1b", "file": "small-q4_0.gguf", "quant": "q4_0"},
}
BACKUP = {
    "kind": "ollama",
    "purpose": "chat",
    "tag": "backup:2b",
    "digest": "sha256:" + "e" * 64,
    "requires": {"arch": ["amd64", "arm64"], "ram_mb": 1001, "accel": ["cpu"]},
    "rank": {"chat": 2},
}
LARGE = {
    "kind": "huggingface",
    "purpose": "chat",
    "repo": "org/large",
    "requires": {"arch": ["amd64"], "ram_mb": 12000, "accel": ["cuda"]},
    "rank": {"chat": 1},
}
EMBED = {**BACKUP, "purpose": "embed", "rank": {"embed": 1}, "tag": "embed:1"}
CANDIDATES = {
    "api": REMOTE,
    "small": SMALL,
    "backup": BACKUP,
    "large": LARGE,
    "embed": EMBED,
}


class TestAiModels(unittest.TestCase):
    def test_a_remote_model_becomes_its_route_declaration(self) -> None:
        self.assertEqual(
            ai_models({"api": REMOTE}),
            [
                {
                    "alias": "openai/fixture",
                    "model": "openai/fixture",
                    "provider": "openai",
                }
            ],
        )

    def test_a_null_model_is_dropped_and_order_is_kept(self) -> None:
        second = {**REMOTE, "alias": "second"}
        models = {"api": None, "two": second, "one": REMOTE}
        self.assertEqual(
            [entry["alias"] for entry in ai_models(models)],
            ["second", "openai/fixture"],
        )

    def test_kind_and_purpose_narrow_the_list(self) -> None:
        self.assertEqual(len(ai_models(CANDIDATES, ARTEFACTS, kind="remote")), 1)
        self.assertEqual(
            [
                entry["key"]
                for entry in ai_models(CANDIDATES, ARTEFACTS, purpose="embed")
            ],
            ["embed"],
        )

    def test_a_served_file_becomes_the_pinned_local_entry(self) -> None:
        [entry] = ai_models({"small": SMALL}, ARTEFACTS)
        self.assertEqual(entry["artefact"], "small-file")
        self.assertEqual(entry["file"], SMALL["serve"]["file"])
        self.assertEqual(
            {key: entry[key] for key in PIN_KEYS},
            {key: ARTEFACTS["small-file"][key] for key in PIN_KEYS},
        )
        self.assertEqual(local_model_refusal(entry), "")

    def test_a_served_file_no_artefact_carries_is_refused(self) -> None:
        with self.assertRaisesRegex(AnsibleFilterError, "0 artefacts"):
            ai_models({"small": SMALL}, {})

    def test_an_entry_that_is_neither_mapping_nor_null_is_refused(self) -> None:
        with self.assertRaisesRegex(AnsibleFilterError, "neither"):
            ai_models({"api": "openai/fixture"})
        with self.assertRaisesRegex(AnsibleFilterError, "not a mapping"):
            ai_models([REMOTE])


class TestDeclaredLocalModels(unittest.TestCase):
    def test_every_shipped_local_model_is_pinned(self) -> None:
        models = declared_local_models()
        self.assertTrue(models)
        for model in models:
            with self.subTest(alias=model["alias"]):
                self.assertEqual(local_model_refusal(model), "")


if __name__ == "__main__":
    unittest.main()
