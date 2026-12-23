from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/svc-registry-cache/tests/e2e/cli/vendor_hit.py"
IMAGE = "ghcr.io/jwilder/dockerize"
OTHER_IMAGE = "quay.io/oauth2-proxy/oauth2-proxy"
INDEX = "sha256:" + "1" * 64
MANIFEST = "sha256:" + "2" * 64
LAYER = "sha256:" + "3" * 64
PAYLOAD = b"layer"


def _load():
    spec = importlib.util.spec_from_file_location("vendor_hit", str(SCRIPT))
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


VENDOR_HIT = _load()


def _line(method: str, path: str, status: int) -> str:
    return (
        f'192.168.205.1 - - [18/Dec/2026:10:00:00 +0000] "{method} /v2/{path} '
        f'HTTP/1.1" {status} 512 "-" "docker/29.0" "-"'
    )


def _pull_log(image: str, layer_status: int) -> list[str]:
    return [
        _line("HEAD", f"{image}/manifests/{INDEX}", 200),
        _line("GET", f"{image}/manifests/{INDEX}", 200),
        _line("GET", f"{image}/manifests/{MANIFEST}", 200),
        _line("GET", f"{image}/blobs/{LAYER}", layer_status),
    ]


class _Cache:
    """Args:
        root: the storage root of one vendor cache.
    """

    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, digest: str) -> Path:
        hexdigest = digest.partition(":")[2]
        return self.root / VENDOR_HIT.BLOBS / hexdigest[:2] / hexdigest / "data"

    def store(self, digest: str) -> None:
        path = self.path(digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.parent / "upload"
        staged.write_bytes(PAYLOAD)
        staged.replace(path)

    def serve(self, digest: str) -> str:
        return read_text(str(self.path(digest)))


class TestSecondPull(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cache = _Cache(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _misses(self, second_pull, log: list[str]) -> list[str]:
        before = VENDOR_HIT.snapshot(self.cache.root)
        second_pull()
        after = VENDOR_HIT.snapshot(self.cache.root)
        requested = VENDOR_HIT.requests("\n".join(log), IMAGE)
        return VENDOR_HIT.misses(requested, before, after, INDEX)

    def _first_pull(self) -> None:
        for digest in (INDEX, MANIFEST, LAYER):
            self.cache.store(digest)

    def _served(self) -> None:
        for digest in (INDEX, MANIFEST, LAYER):
            self.cache.serve(digest)

    def test_a_pull_served_from_storage_is_a_hit(self) -> None:
        self._first_pull()

        self.assertEqual(self._misses(self._served, _pull_log(IMAGE, 200)), [])

    def test_a_blob_the_cache_lacked_is_a_miss(self) -> None:
        self.cache.store(INDEX)
        self.cache.store(MANIFEST)

        found = self._misses(lambda: self.cache.store(LAYER), _pull_log(IMAGE, 200))

        self.assertEqual(len(found), 1)
        self.assertIn(LAYER, found[0])

    def test_a_blob_fetched_upstream_again_is_a_miss(self) -> None:
        self._first_pull()

        found = self._misses(lambda: self.cache.store(LAYER), _pull_log(IMAGE, 200))

        self.assertEqual(len(found), 1)
        self.assertIn(LAYER, found[0])

    def test_a_pull_that_fetched_no_blob_proves_nothing(self) -> None:
        self._first_pull()

        found = self._misses(self._served, _pull_log(IMAGE, 200)[:3])

        self.assertEqual(len(found), 1)

    def test_a_pull_that_bypassed_the_front_is_a_miss(self) -> None:
        self._first_pull()

        self.assertEqual(len(self._misses(self._served, [])), 2)

    def test_a_failed_request_is_a_miss(self) -> None:
        self._first_pull()

        found = self._misses(self._served, _pull_log(IMAGE, 502))

        self.assertEqual(len(found), 1)
        self.assertIn("502", found[0])


class TestRequests(unittest.TestCase):
    def test_only_digests_of_the_pulled_image_count(self) -> None:
        log = [
            *_pull_log(IMAGE, 200),
            *_pull_log(OTHER_IMAGE, 404),
            _line("GET", f"{IMAGE}-extra/blobs/{LAYER}", 404),
            _line("GET", f"{IMAGE}/manifests/v0.17.1", 404),
            _line("GET", "", 200),
        ]

        self.assertEqual(
            VENDOR_HIT.requests("\n".join(log), IMAGE),
            {
                f"manifests/{INDEX}": {200},
                f"manifests/{MANIFEST}": {200},
                f"blobs/{LAYER}": {200},
            },
        )


if __name__ == "__main__":
    unittest.main()
