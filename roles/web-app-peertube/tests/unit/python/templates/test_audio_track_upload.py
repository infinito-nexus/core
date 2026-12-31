# covers: roles/web-app-peertube/** roles/sys-svc-proxy/templates/** utils/** group_vars/** plugins/** library/** templates/**
from __future__ import annotations

import unittest

from .._inventory import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    UPSTREAM,
    render,
)
from ._vhost import picked, upload

VIDEO = "/api/v1/videos/9c9de5e8-0a1e-484a-b099-e80766180a6d"


class TestAudioTrackUpload(unittest.TestCase):
    TRACKS = (
        f"{VIDEO}/audio-tracks/de",
        f"{VIDEO}/audio-tracks/pt-BR",
        "/api/v1/videos/42/audio-tracks/zh-Hans",
    )

    def test_a_track_may_be_as_large_as_a_video(self) -> None:
        video = upload("/api/v1/videos/upload")
        for path in self.TRACKS:
            with self.subTest(path=path):
                track = upload(path)
                self.assertEqual(track.limit, video.limit)
                self.assertEqual(track.announced_limit, video.announced_limit)

    def test_a_track_is_passed_on_while_it_arrives(self) -> None:
        for path in self.TRACKS:
            with self.subTest(path=path):
                self.assertEqual(upload(path).request_buffering, "off")

    def test_a_track_takes_only_the_methods_a_fork_serves_there(self) -> None:
        for path in self.TRACKS:
            with self.subTest(path=path):
                directives = picked(path).directives
                self.assertEqual(
                    directives.get("limit_except", "").split(),
                    ["PUT", "DELETE", "OPTIONS"],
                )
                self.assertEqual(directives["deny"], "all")

    def test_a_track_reaches_the_same_upstream_as_the_api(self) -> None:
        for path in self.TRACKS:
            with self.subTest(path=path):
                self.assertEqual(
                    upload(path).upstream, upload("/api/v1/videos").upstream
                )


class TestOtherVideoPaths(unittest.TestCase):
    def test_every_other_path_keeps_the_limit_of_the_api(self) -> None:
        api = upload("/api/v1/videos")
        for path in (
            VIDEO,
            f"{VIDEO}/audio-tracks",
            f"{VIDEO}/audio-tracks/de/more",
            f"{VIDEO}/captions/de",
            f"{VIDEO}/thumbnail/audio-tracks",
            "/api/v1/video-playlists/7/audio-tracks/de",
        ):
            with self.subTest(path=path):
                self.assertEqual(upload(path), api)
        self.assertNotEqual(api.limit, upload("/api/v1/videos/upload").limit)

    def test_every_large_upload_is_passed_on_while_it_arrives(self) -> None:
        api = upload("/api/v1/videos")
        for path in (
            "/api/v1/videos/upload",
            f"{VIDEO}/studio/edit",
            "/api/v1/videos/upload-resumable",
            f"{VIDEO}/source/replace-resumable",
            "/api/v1/users/42/imports/import-resumable",
        ):
            with self.subTest(path=path):
                large = upload(path)
                self.assertEqual(large.request_buffering, "off")
                self.assertEqual(large.upstream, api.upstream)

    def test_the_video_uploads_keep_their_locations(self) -> None:
        self.assertEqual(
            upload("/api/v1/videos/upload-resumable").limit,
            str(render("{{ PEERTUBE_UPLOAD_RESUMABLE_MAX_SIZE }}", UPSTREAM)),
        )
        self.assertEqual(
            picked("/api/v1/videos/upload"), picked(f"{VIDEO}/studio/edit")
        )


if __name__ == "__main__":
    unittest.main()
