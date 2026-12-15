from __future__ import annotations

import unittest
from datetime import date, timedelta

from utils.update.models.registry import (
    DEPRECATION_WINDOW_DAYS,
    OLLAMA_MANIFEST,
    ollama,
    remote,
)

from ._fake import FakeUpstream, model, sha

TODAY = date(2026, 12, 14)
MINI = model(
    "mini",
    kind="remote",
    version="5.4.0",
    provider="openai",
    family="gpt-mini",
    model="openai/gpt-5.4-mini",
    alias="openai/gpt-5.4-mini",
)


def _entry(provider: str = "openai", retires: date | None = None) -> dict:
    entry = {"litellm_provider": provider, "mode": "chat"}
    if retires:
        entry["deprecation_date"] = retires.isoformat()
    return entry


class TestRemote(unittest.TestCase):
    def test_a_point_release_of_the_family_moves_model_alias_and_version(self) -> None:
        registry = {
            "gpt-5.4-mini": _entry(),
            "gpt-5.5-mini": _entry(),
        }
        (bump,) = remote(MINI, registry, TODAY).bumps
        self.assertEqual(bump.level, "minor")
        self.assertEqual(
            bump.manifest,
            {
                "model": "openai/gpt-5.5-mini",
                "alias": "openai/gpt-5.5-mini",
                "version": "5.5.0",
            },
        )

    def test_negative_control_other_families_providers_and_snapshots_stay(self) -> None:
        registry = {
            "gpt-5.4-mini": _entry(),
            "gpt-5.9-nano": _entry(),
            "gpt-5.9-mini-2026-12-01": _entry(),
            "gpt-5.9-mini": _entry(provider="azure"),
            "gpt-5.8-mini": {**_entry(), "mode": "embedding"},
        }
        answer = remote(MINI, registry, TODAY)
        self.assertEqual((answer.bumps, answer.newer), ((), ""))

    def test_a_new_generation_is_a_separate_major_bump(self) -> None:
        registry = {
            "gpt-5.4-mini": _entry(),
            "gpt-5.5-mini": _entry(),
            "gpt-6.0-mini": _entry(),
        }
        answer = remote(MINI, registry, TODAY)
        self.assertEqual([b.level for b in answer.bumps], ["minor", "major"])
        self.assertEqual(answer.bumps[1].manifest["model"], "openai/gpt-6.0-mini")
        self.assertEqual(answer.newer, "gpt-6.0-mini")

    def test_a_near_retirement_is_recorded_and_a_far_one_is_not(self) -> None:
        near = TODAY + timedelta(days=DEPRECATION_WINDOW_DAYS)
        far = TODAY + timedelta(days=DEPRECATION_WINDOW_DAYS + 1)
        (bump,) = remote(MINI, {"gpt-5.4-mini": _entry(retires=near)}, TODAY).bumps
        self.assertEqual(bump.manifest, {"deprecates": near.isoformat()})
        self.assertEqual(
            remote(MINI, {"gpt-5.4-mini": _entry(retires=far)}, TODAY).bumps, ()
        )

    def test_a_retiring_successor_is_no_successor(self) -> None:
        registry = {
            "gpt-5.4-mini": _entry(),
            "gpt-5.5-mini": _entry(retires=TODAY + timedelta(days=10)),
        }
        self.assertEqual(remote(MINI, registry, TODAY).bumps, ())

    def test_a_move_drops_a_recorded_retirement(self) -> None:
        dated = model("mini", **{**_mini_entry(), "deprecates": "2027-01-14"})
        registry = {"gpt-5.4-mini": _entry(), "gpt-5.5-mini": _entry()}
        (bump,) = remote(dated, registry, TODAY).bumps
        self.assertIsNone(bump.manifest["deprecates"])

    def test_an_unlisted_model_is_reported_not_bumped(self) -> None:
        answer = remote(MINI, {}, TODAY)
        self.assertEqual(answer.bumps, ())
        self.assertIn("gpt-5.4-mini", answer.reports[0])


def _mini_entry() -> dict:
    return {
        "kind": "remote",
        "version": "5.4.0",
        "provider": "openai",
        "family": "gpt-mini",
        "model": "openai/gpt-5.4-mini",
    }


class TestOllama(unittest.TestCase):
    MANIFEST = b'{"schemaVersion": 2}'
    URL = OLLAMA_MANIFEST.format(name="library/lfm3", tag="1.7b-q4_0")

    def _model(self, digest: str):
        return model(
            "lfm",
            kind="ollama",
            version="3.0.0",
            tag="lfm3:1.7b-q4_0",
            digest=digest,
        )

    def test_a_moved_tag_is_a_patch_bump_to_the_new_digest(self) -> None:
        upstream = FakeUpstream({self.URL: self.MANIFEST})
        (bump,) = ollama(self._model("sha256:" + "0" * 64), upstream.get).bumps
        self.assertEqual(bump.level, "patch")
        self.assertEqual(
            bump.manifest,
            {"digest": "sha256:" + sha(self.MANIFEST), "version": "3.0.1"},
        )

    def test_negative_control_an_unmoved_tag_stays(self) -> None:
        upstream = FakeUpstream({self.URL: self.MANIFEST})
        current = self._model("sha256:" + sha(self.MANIFEST))
        self.assertEqual(ollama(current, upstream.get).bumps, ())


if __name__ == "__main__":
    unittest.main()
