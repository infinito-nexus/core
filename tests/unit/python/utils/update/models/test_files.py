from __future__ import annotations

import unittest

from utils.update.models.files import (
    ARGOS_INDEX,
    GITHUB_RELEASES,
    HUB_API,
    argos,
    github_release,
    huggingface,
)

from ._fake import (
    HUB_REPO,
    NEW,
    OLD,
    FakeUpstream,
    argos_package,
    artefact,
    as_json,
    hub_url,
    model,
    sha,
)

CONFIG_OLD = b'{"layers": 2}'
CONFIG_NEW = b'{"layers": 3}'
TINY = model("tiny", kind="huggingface", version="1.0.0", repo=HUB_REPO)
HUB_FILES = [
    artefact("tiny.gguf", hub_url(OLD, "tiny.gguf"), OLD, "a" * 64, "100"),
    artefact(
        "tiny.json",
        hub_url(OLD, "config/tiny.json"),
        OLD,
        sha(CONFIG_OLD),
        str(len(CONFIG_OLD)),
    ),
]


def _hub(gguf_sha: str, config: bytes, names=("tiny.gguf", "config/tiny.json")):
    siblings = [{"rfilename": name, "size": 1} for name in names]
    for sibling in siblings:
        if sibling["rfilename"].endswith(".gguf"):
            sibling["lfs"] = {"sha256": gguf_sha, "size": 200}
    info = {
        "sha": NEW,
        "lastModified": "2026-09-01T10:00:00.000Z",
        "siblings": siblings,
    }
    return FakeUpstream(
        {
            HUB_API.format(repo=HUB_REPO): as_json(info),
            hub_url(NEW, "config/tiny.json"): config,
        }
    )


class TestHuggingFace(unittest.TestCase):
    def test_a_changed_file_moves_every_bound_file_together(self) -> None:
        answer = huggingface(TINY, HUB_FILES, _hub("b" * 64, CONFIG_OLD).get)
        (bump,) = answer.bumps
        self.assertEqual((bump.level, bump.manifest), ("patch", {"version": "1.0.1"}))
        self.assertEqual(
            bump.files,
            {
                "tiny.gguf": {
                    "url": hub_url(NEW, "tiny.gguf"),
                    "revision": NEW,
                    "sha256": "b" * 64,
                    "bytes": "200",
                },
                "tiny.json": {
                    "url": hub_url(NEW, "config/tiny.json"),
                    "revision": NEW,
                    "sha256": sha(CONFIG_OLD),
                    "bytes": str(len(CONFIG_OLD)),
                },
            },
        )
        self.assertEqual(str(answer.since), "2026-09-01")

    def test_a_changed_small_file_is_read_and_hashed(self) -> None:
        (bump,) = huggingface(TINY, HUB_FILES, _hub("a" * 64, CONFIG_NEW).get).bumps
        self.assertEqual(bump.files["tiny.json"]["sha256"], sha(CONFIG_NEW))

    def test_negative_control_a_commit_changing_no_pinned_file_stays(self) -> None:
        answer = huggingface(TINY, HUB_FILES, _hub("a" * 64, CONFIG_OLD).get)
        self.assertEqual((answer.bumps, answer.newer), ((), ""))

    def test_a_file_missing_at_main_is_reported_not_bumped(self) -> None:
        upstream = _hub("b" * 64, CONFIG_OLD, names=("tiny.gguf",))
        answer = huggingface(TINY, HUB_FILES, upstream.get)
        self.assertEqual(answer.bumps, ())
        self.assertIn("config/tiny.json", answer.reports[0])


RELEASE_REPO = "acme/segmenter"
SEG = model(
    "seg", kind="github_release", purpose="segment", version="0.0.1", repo=RELEASE_REPO
)
ASSET_BODY = b"onnx-bytes"


def _release_url(tag: str, name: str = "en.onnx") -> str:
    return f"https://github.com/{RELEASE_REPO}/releases/download/{tag}/{name}"


SEG_FILES = [artefact("seg-en.onnx", _release_url("v0.0.1"), "v0.0.1")]


def _release(tag: str, assets: list[dict], **flags: bool) -> dict:
    return {
        "tag_name": tag,
        "published_at": "2026-08-01T00:00:00Z",
        "assets": assets,
        **flags,
    }


def _releases(*releases: dict, extra: dict | None = None) -> FakeUpstream:
    return FakeUpstream(
        {
            GITHUB_RELEASES.format(repo=RELEASE_REPO): as_json(list(releases)),
            **(extra or {}),
        }
    )


class TestGithubRelease(unittest.TestCase):
    def test_a_point_release_and_a_generation_open_separate_bumps(self) -> None:
        upstream = _releases(
            _release(
                "v0.0.2",
                [{"name": "en.onnx", "size": 7, "digest": "sha256:" + "c" * 64}],
            ),
            _release("v1.0.0", [{"name": "en.onnx", "size": 0}]),
            _release("v2.0.0", [], prerelease=True),
            _release("v3.0.0", [], draft=True),
            extra={_release_url("v1.0.0"): ASSET_BODY},
        )
        answer = github_release(SEG, SEG_FILES, upstream.get)
        self.assertEqual([b.level for b in answer.bumps], ["patch", "major"])
        self.assertEqual(
            answer.bumps[0].files["seg-en.onnx"],
            {
                "url": _release_url("v0.0.2"),
                "revision": "v0.0.2",
                "sha256": "c" * 64,
                "bytes": "7",
            },
        )
        self.assertEqual(
            answer.bumps[1].files["seg-en.onnx"]["sha256"], sha(ASSET_BODY)
        )
        self.assertEqual(answer.bumps[1].manifest, {"version": "1.0.0"})
        self.assertEqual(answer.newer, "v1.0.0")

    def test_a_release_without_the_asset_is_reported_not_bumped(self) -> None:
        upstream = _releases(_release("v0.0.2", [{"name": "de.onnx", "size": 7}]))
        answer = github_release(SEG, SEG_FILES, upstream.get)
        self.assertEqual(answer.bumps, ())
        self.assertIn("seg-en.onnx", answer.reports[0])


ARGOS = model("argos", kind="argos", purpose="translate", version="1.0.0")


def _argos_url(stem: str, revision: str) -> str:
    return f"https://argos-net.com/v1/{stem}-{revision}.argosmodel"


class TestArgos(unittest.TestCase):
    def test_newer_packages_rewrite_their_pins_and_a_major_step_splits_off(
        self,
    ) -> None:
        de, fr = argos_package(5, 6), argos_package(9)
        index = [
            {"links": [_argos_url("translate-en_de", "1_9")]},
            {"links": [_argos_url("translate-en_fr", "2_0")]},
            {"links": [_argos_url("translate-en_it", "1_0")]},
            {"links": [_argos_url("translate-en_es", "1_0")]},
        ]
        upstream = FakeUpstream(
            {
                ARGOS_INDEX: as_json(index),
                _argos_url("translate-en_de", "1_9"): de,
                _argos_url("translate-en_fr", "2_0"): fr,
            }
        )
        files = [
            artefact("argos-en_de", _argos_url("translate-en_de", "1_3"), "1_3"),
            artefact("argos-en_fr", _argos_url("translate-en_fr", "1_9"), "1_9"),
            artefact("argos-en_es", _argos_url("translate-en_es", "1_0"), "1_0"),
        ]
        answer = argos(ARGOS, files, index, upstream.get)
        minor, major = answer.bumps
        self.assertEqual((minor.level, minor.manifest), ("minor", {"version": "1.1.0"}))
        self.assertEqual(
            minor.files,
            {
                "argos-en_de": {
                    "url": _argos_url("translate-en_de", "1_9"),
                    "revision": "1_9",
                    "sha256": sha(de),
                    "bytes": str(len(de)),
                    "unpacked_bytes": "11",
                }
            },
        )
        self.assertEqual((major.level, list(major.files)), ("major", ["argos-en_fr"]))


if __name__ == "__main__":
    unittest.main()
