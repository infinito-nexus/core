# covers: meta/categories.yml meta/distros.yml meta/lifecycle.yml roles/**
from __future__ import annotations

import json
import os
import tempfile
import unittest
import unittest.mock as mock
import urllib.error
from pathlib import Path

from utils.cache.files import read_text
from utils.docker import platforms, registry
from utils.docker.image.discovery import RUNNER_ROLE
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.update import docker
from utils.update.docker import (
    DockerImageVersionEntry,
    _registry_cursor,
    collect_entries,
    sourced_services,
    update_config_versions,
)
from utils.update.docker.tags import fetch_dockerhub_tags, fetch_mcr_tags

SOURCED = """bundled:
  image: example/app
  version: v1.0.0
  update:
    type: http_regex
    url: https://example.invalid/bundle
    pattern: "app:(v[0-9.]+)"
tracked:
  image: example/side
  version: v2.0.0
  other_version: v3.0.0
  update:
    - key: other_version
      type: git_tags
      repository: https://example.invalid/side.git
plain:
  image: example/plain
  version: v4.0.0
  nested:
    image: example/nested
    version: v5.0.0
"""


class TestRegistryCursor(unittest.TestCase):
    def test_v_prefixed_pin_seeds_cursor(self) -> None:
        self.assertEqual(_registry_cursor("v19.1.1"), "v")

    def test_bare_numeric_pin_scans_from_start(self) -> None:
        self.assertIsNone(_registry_cursor("19.1.1"))


class TestDeclaredSource(unittest.TestCase):
    def test_a_version_with_its_own_source_is_left_to_that_source(self) -> None:
        root = Path(tempfile.mkdtemp())
        config = root / "roles" / "web-app-example" / ROLE_FILE_META_SERVICES
        config.parent.mkdir(parents=True)
        config.write_text(SOURCED, encoding="utf-8")

        self.assertEqual(sourced_services(config), {"bundled"})
        self.assertEqual(
            sorted(entry.service for entry in collect_entries(root)),
            ["plain", "tracked"],
        )


class TestUpdateDocker(unittest.TestCase):
    def test_update_config_versions_updates_only_target_services(self) -> None:
        original = """moodle:
  version:            "4.5" # Keep comment
  image:              bitnamilegacy/moodle
nginx:
  version:            alpine
  image:              nginx
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "main.yml"
            config_path.write_text(original, encoding="utf-8")

            changed = update_config_versions(config_path, {"moodle": "5.0"})

            self.assertTrue(changed)
            updated = read_text(str(config_path))
            self.assertIn('version:            "5.0" # Keep comment', updated)
            self.assertIn("version:            alpine", updated)
            self.assertNotIn('version:            "4.5" # Keep comment', updated)

    def test_a_bump_drops_the_image_tag_suppression_of_the_old_tag(self) -> None:
        original = """penpot:
  image: penpotapp/exporter
  version: "2.18.5"
  security:
    suppressions:
      # nocheck: cve upstream ships no rebuild yet
      - image_tag: "2.18.5"
        until: 2026-12-31
# nocheck: shared
nginx:
  image: nginx
  version: "1.29"
  security:
    suppressions:
      # nocheck: cve upstream ships no rebuild yet
      - image_tag: "1.29"
        until: 2026-12-31
"""
        expected = original.replace(
            """  version: "2.18.5"
  security:
    suppressions:
      # nocheck: cve upstream ships no rebuild yet
      - image_tag: "2.18.5"
        until: 2026-12-31
""",
            '  version: "2.18.6"\n',
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "main.yml"
            config_path.write_text(original, encoding="utf-8")

            update_config_versions(config_path, {"penpot": "2.18.6"})

            self.assertEqual(read_text(str(config_path)), expected)


ALL_PLATFORMS = {"linux/amd64", "linux/arm64"}
REDIS = DockerImageVersionEntry(
    role=RUNNER_ROLE,
    service="redis",
    image="redis",
    version="8.12.0-alpine",
    config_path=Path("compose.yml"),
)


def _published(offered: dict[str, set[str] | None]):
    def _lookup(_image: str, reference: str) -> set[str] | None:
        return offered.get(reference)

    return mock.patch.object(docker, "upstream_platforms", side_effect=_lookup)


class TestUnpublishedTagsAreWithheld(unittest.TestCase):
    def _outdated(self, latest: set[str] | None):
        with (
            _published({"8.12.0-alpine": ALL_PLATFORMS, "8.12.1-alpine": latest}),
            mock.patch.dict(os.environ, {"INFINITO_WORKER_FETCH": "1"}),
            mock.patch.object(
                docker,
                "fetch_dockerhub_tags",
                return_value=["8.12.0-alpine", "8.12.1-alpine"],
            ),
        ):
            return [update.latest for update in docker.outdated([REDIS])]

    def test_a_tag_listed_before_its_manifest_is_pushed_is_withheld(self) -> None:
        self.assertEqual(self._outdated(None), [])

    def test_a_tag_missing_a_platform_of_the_pin_is_withheld(self) -> None:
        self.assertEqual(self._outdated({"linux/arm64"}), [])

    def test_a_tag_on_every_platform_of_the_pin_moves(self) -> None:
        self.assertEqual(self._outdated(ALL_PLATFORMS), ["8.12.1-alpine"])

    def test_an_indeterminate_pin_needs_only_a_published_tag(self) -> None:
        with _published({"2.0": {"linux/amd64"}}):
            self.assertTrue(docker.publishes_every_platform("app", "1.0", "2.0"))

    def test_a_release_group_is_checked_on_the_tag_it_is_held_to(self) -> None:
        group = [
            DockerImageVersionEntry(
                role=RUNNER_ROLE,
                service=image.split("/")[1],
                image=image,
                version="1.0",
                config_path=Path("compose.yml"),
            )
            for image in ("jitsi/web", "jitsi/jvb")
        ]
        tags = {"jitsi/web": ["1.0", "1.1", "1.2"], "jitsi/jvb": ["1.0", "1.1"]}

        def _lookup(image: str, reference: str) -> set[str]:
            if (image, reference) == ("jitsi/web", "1.1"):
                return {"linux/amd64"}
            return ALL_PLATFORMS

        with (
            mock.patch.object(docker, "upstream_platforms", side_effect=_lookup),
            mock.patch.dict(os.environ, {"INFINITO_WORKER_FETCH": "1"}),
            mock.patch.object(docker, "fetch_dockerhub_tags", side_effect=tags.get),
        ):
            self.assertEqual(docker.outdated(group), [])


def _index(*specs: dict[str, str]) -> dict:
    return {"manifests": [{"platform": spec} for spec in specs]}


AMD64 = {"os": "linux", "architecture": "amd64"}
ARM64 = {"os": "linux", "architecture": "arm64"}
ARM_V6 = {"os": "linux", "architecture": "arm", "variant": "v6"}
ARM_V7 = {"os": "linux", "architecture": "arm", "variant": "v7"}


class TestPlatformCoverage(unittest.TestCase):
    def setUp(self) -> None:
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        for patcher in (
            mock.patch.object(registry, "_CACHE_ROOT", Path(cache.name)),
            mock.patch.dict(os.environ, {"INFINITO_GHCR_MIRROR_PREFIX": ""}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _covers(self, pin: dict, candidate: dict) -> bool:
        published = {"1.0": pin, "1.1": candidate}
        with mock.patch.object(
            platforms, "fetch_manifest", side_effect=lambda _image, ref: published[ref]
        ):
            return docker.publishes_every_platform("app", "1.0", "1.1")

    def _probed(self, index: dict, digest: str) -> tuple[set[str] | None, str, int]:
        with (
            mock.patch.object(platforms, "fetch_manifest", return_value=index) as reads,
            mock.patch.object(platforms, "manifest_digest", return_value=digest),
        ):
            found, source = platforms.manifest_platforms_probed("app", "1.0")
        return found, source, reads.call_count

    def test_a_tag_dropping_an_arm_variant_of_the_pin_is_withheld(self) -> None:
        self.assertFalse(
            self._covers(_index(AMD64, ARM_V6, ARM_V7), _index(AMD64, ARM_V7))
        )

    def test_the_variant_an_architecture_implies_equals_none(self) -> None:
        self.assertTrue(self._covers(_index({**ARM64, "variant": "v8"}), _index(ARM64)))

    def test_a_cached_partial_pin_does_not_hide_a_dropped_platform(self) -> None:
        registry.cache_write("platforms", ["linux/amd64"], "sha256:pin")
        with mock.patch.object(platforms, "manifest_digest", return_value="sha256:pin"):
            self.assertFalse(self._covers(_index(AMD64, ARM64), _index(AMD64)))

    def test_a_tag_repushed_with_a_platform_more_is_read_again(self) -> None:
        self._probed(_index(AMD64), "sha256:a")
        found, source, _reads = self._probed(_index(AMD64, ARM64), "sha256:b")
        self.assertEqual((found, source), ({"linux/amd64", "linux/arm64"}, "upstream"))

    def test_an_unmoved_tag_is_answered_from_the_cache(self) -> None:
        self._probed(_index(AMD64, ARM64), "sha256:a")
        found, source, reads = self._probed(_index(AMD64), "sha256:a")
        self.assertEqual(
            (found, source, reads), ({"linux/amd64", "linux/arm64"}, "cache", 0)
        )


def _hub_page(names: list[str], next_url: str | None = None) -> mock.MagicMock:
    page = mock.MagicMock()
    page.__enter__.return_value = page
    page.read.return_value = json.dumps(
        {"results": [{"name": name} for name in names], "next": next_url}
    ).encode()
    return page


class TestDockerHubTagsFallback(unittest.TestCase):
    def _fetch(self, hub) -> tuple[list[str], mock.MagicMock]:
        with (
            mock.patch("urllib.request.urlopen", side_effect=hub),
            mock.patch(
                "utils.update.docker.tags.fetch_registry_tags",
                return_value=["8.4", "8.5"],
            ) as listed,
        ):
            return fetch_dockerhub_tags("php"), listed

    def test_a_rate_limited_hub_falls_back_to_the_registry(self) -> None:
        limited = urllib.error.HTTPError("url", 429, "Too Many Requests", {}, None)
        found, listed = self._fetch(limited)
        self.assertEqual(found, ["8.4", "8.5"])
        listed.assert_called_once_with("php")

    def test_an_empty_hub_listing_falls_back_to_the_registry(self) -> None:
        found, listed = self._fetch([_hub_page([])])
        self.assertEqual(found, ["8.4", "8.5"])
        listed.assert_called_once_with("php")

    def test_a_hub_answer_that_is_no_object_falls_back_to_the_registry(self) -> None:
        page = _hub_page([])
        page.read.return_value = b"[]"
        found, listed = self._fetch([page])
        self.assertEqual(found, ["8.4", "8.5"])
        listed.assert_called_once_with("php")

    def test_a_readable_hub_is_not_replaced(self) -> None:
        found, listed = self._fetch([_hub_page(["8.6", "8.5"])])
        self.assertEqual(found, ["8.6", "8.5"])
        listed.assert_not_called()

    def test_a_partial_registry_listing_keeps_the_hub_tags_read(self) -> None:
        limited = urllib.error.HTTPError("url", 429, "Too Many Requests", {}, None)
        listing = [
            (
                200,
                {"Link": '</v2/library/php/tags/list?last=8.4>; rel="next"'},
                b'{"tags": ["8.4"]}',
            ),
            (200, {}, b'{"tags": "8.5"}'),
        ]
        with (
            mock.patch(
                "urllib.request.urlopen",
                side_effect=[_hub_page(["8.6"], "https://hub/page-2"), limited],
            ),
            mock.patch.object(registry, "_request", side_effect=listing),
        ):
            self.assertEqual(fetch_dockerhub_tags("php"), ["8.6"])


class TestGhcrPaging(unittest.TestCase):
    def test_a_release_behind_the_first_page_is_found(self) -> None:
        listing = {
            "n=1000": (
                200,
                {"Link": '</v2/example/app/tags/list?last=v1.0.0>; rel="next"'},
                b'{"tags": ["v1.0.0"]}',
            ),
            "last=v1.0.0": (200, {}, b'{"tags": ["v2.0.0"]}'),
        }

        def _request(url, *_args, **_kwargs):
            return listing[url.partition("?")[2]]

        with mock.patch.object(registry, "_request", side_effect=_request):
            self.assertEqual(
                docker.fetch_image_tags("ghcr.io/example/app", "v1.0.0"),
                ["v1.0.0", "v2.0.0"],
            )


_MCR_TAGS = "https://mcr.microsoft.com/v2/dotnet/runtime/tags/list?n=100"
_MCR_NEXT = "https://mcr.microsoft.com/v2/dotnet/runtime/tags/list?last=a"


class TestMcrPaging(unittest.TestCase):
    def _page(self, link: str) -> tuple[list[str], list[str]]:
        pages = []
        for found, header in ((["a"], f'<{link}>; rel="next"'), (["b"], "")):
            page = mock.MagicMock()
            page.__enter__.return_value = page
            page.read.return_value = json.dumps({"tags": found}).encode()
            page.headers = {"Link": header}
            pages.append(page)
        with mock.patch("urllib.request.urlopen", side_effect=pages) as opened:
            tags = fetch_mcr_tags("mcr.microsoft.com/dotnet/runtime")
        return tags, [call.args[0].full_url for call in opened.call_args_list]

    def test_a_link_next_on_the_registry_pages(self) -> None:
        for link in ("/v2/dotnet/runtime/tags/list?last=a", _MCR_NEXT):
            with self.subTest(link=link):
                self.assertEqual(self._page(link), (["a", "b"], [_MCR_TAGS, _MCR_NEXT]))

    def test_a_link_next_off_the_registry_stops_paging(self) -> None:
        for link in (
            "https://evil.example/v2/dotnet/runtime/tags/list?last=a",
            "http://mcr.microsoft.com/v2/dotnet/runtime/tags/list?last=a",
            "//evil.example/v2/dotnet/runtime/tags/list?last=a",
        ):
            with self.subTest(link=link):
                self.assertEqual(self._page(link), (["a"], [_MCR_TAGS]))


if __name__ == "__main__":
    unittest.main()
