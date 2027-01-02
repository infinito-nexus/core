from __future__ import annotations

import json
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from crossposter.sources import peertube

from utils.cache.files import read_text

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> object:
    return json.loads(read_text(str(FIXTURES / name)))


def fake_get_json(url: str, headers: dict[str, str]) -> object:
    parsed = urllib.parse.urlparse(url)
    if parsed.path.startswith("/api/v1/videos/"):
        detail = fixture("peertube/video_detail.json")
        return dict(detail, uuid=parsed.path.rsplit("/", 1)[-1])
    start = int(dict(urllib.parse.parse_qsl(parsed.query))["start"])
    listing = fixture("peertube/videos.json")
    return dict(listing, data=listing["data"][start:])


class TestParse(unittest.TestCase):
    def test_a_published_public_video_carries_title_description_tags_and_one_mp4(
        self,
    ) -> None:
        video = fixture("peertube/videos.json")["data"][0]
        item = peertube.parse_video(video, fixture("peertube/video_detail.json"))
        self.assertEqual(item.title, video["name"])
        self.assertTrue(item.text.startswith("Full description"))
        self.assertEqual(item.tags, ("talk", "fediverse"))
        self.assertEqual(item.media[0].mime, "video/mp4")
        self.assertEqual(item.media[0].size, 52_428_800)
        self.assertTrue(item.media[0].url.endswith("-1080.mp4"))
        self.assertEqual(item.cursor, video["publishedAt"])

    def test_only_published_public_videos_pass(self) -> None:
        videos = fixture("peertube/videos.json")["data"]
        self.assertEqual(
            [peertube.published_public(video) for video in videos], [True, False, False]
        )


class TestPolling(unittest.TestCase):
    def test_public_listings_are_read_without_a_token_that_would_expire(self) -> None:
        def expired(url: str, headers: dict[str, str]) -> object:
            if "Authorization" in headers:
                raise peertube.web.RequestError(url, 401, {}, "Token is invalid")
            return fake_get_json(url, headers)

        with patch.object(peertube.web, "get_json", expired):
            source = peertube.PeerTubeSource(
                "https://video.example", "press_channel", "a token of yesterday"
            )
            cursor = source.newest_cursor()
            items = source.fetch("2026-10-22T09:00:00.000Z")
        self.assertEqual(cursor, "2026-10-22T10:30:00.000Z")
        self.assertEqual([item.title for item in items], ["Conference talk"])

    def test_the_newest_video_becomes_the_activation_cursor(self) -> None:
        with patch.object(peertube.web, "get_json", fake_get_json):
            cursor = peertube.PeerTubeSource(
                "https://video.example", "press_channel", "token"
            ).newest_cursor()
        self.assertEqual(cursor, "2026-10-22T10:30:00.000Z")

    def test_fetch_forwards_only_newer_published_public_videos_oldest_first(
        self,
    ) -> None:
        with patch.object(peertube.web, "get_json", fake_get_json):
            items = peertube.PeerTubeSource(
                "https://video.example", "press_channel", "token"
            ).fetch("2026-10-22T09:00:00.000Z")
        self.assertEqual([item.title for item in items], ["Conference talk"])

    def test_a_long_backlog_is_read_from_its_oldest_video_and_none_is_lost(
        self,
    ) -> None:
        seen = self._forwarded([f"2026-11-{index:03}" for index in range(250)])
        self.assertEqual(seen, [f"video {index:03}" for index in range(250)])

    def test_videos_of_one_moment_are_all_forwarded_when_a_poll_ends_among_them(
        self,
    ) -> None:
        moments = [
            f"2026-11-{19 if 19 <= index <= 24 else index:03}" for index in range(30)
        ]
        self.assertEqual(
            sorted(self._forwarded(moments)),
            [f"video {index:03}" for index in range(30)],
        )

    def _forwarded(self, moments: list[str]) -> list[str]:
        """Args:
            moments: the publication time of every waiting video, oldest first.

        Returns:
            The titles of the videos the source hands over, poll after poll,
            until nothing waits.
        """
        sample = fixture("peertube/videos.json")["data"][0]
        backlog = [
            dict(sample, name=f"video {index:03}", publishedAt=moment)
            for index, moment in reversed(list(enumerate(moments)))
        ]

        def listing(url: str, headers: dict[str, str]) -> object:
            parsed = urllib.parse.urlparse(url)
            if parsed.path.startswith("/api/v1/videos/"):
                return fake_get_json(url, headers)
            query = dict(urllib.parse.parse_qsl(parsed.query))
            start = int(query["start"])
            return {"data": backlog[start : start + int(query["count"])]}

        source = peertube.PeerTubeSource("https://video.example", "press_channel", "")
        cursor, seen = "2026-11", []
        with patch.object(peertube.web, "get_json", listing):
            while items := source.fetch(cursor):
                seen += [item.title for item in items]
                cursor = items[-1].cursor
        return seen
