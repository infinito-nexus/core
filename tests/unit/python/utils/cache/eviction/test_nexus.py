# covers: tests/unit/python/utils/cache/eviction/_helpers.py utils/cache/evict.py utils/cache/eviction/nexus.py
from __future__ import annotations

import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from typing import Self
from unittest.mock import patch

from utils.cache import evict
from utils.cache.eviction.nexus import Asset, NexusRest, nexus_from_env

from ._helpers import AMPLE, DAY, FREE, NOW, _run, _settings

ALL_TASKS = frozenset(
    {evict.CLEANUP_TASK, evict.ASSET_BLOB_CLEANUP_TASK, evict.COMPACT_TASK}
)


class FakeNexus:
    def __init__(self, assets: list[Asset], overhead: int, tasks: frozenset) -> None:
        """
        Args:
            assets: the assets the blob store holds.
            overhead: bytes the blob store holds beside its assets.
            tasks: the task types Nexus has scheduled.
        """
        self.live = {asset.id: asset for asset in assets}
        self.unused = 0
        self.soft_deleted = 0
        self.overhead = overhead
        self.tasks = tasks
        self.deleted: list[str] = []
        self.runs: list[str] = []

    def used(self) -> int:
        return (
            self.overhead
            + self.unused
            + self.soft_deleted
            + sum(asset.size for asset in self.live.values())
        )

    def assets(self) -> list[Asset]:
        return list(self.live.values())

    def delete(self, asset_id: str) -> None:
        self.unused += self.live.pop(asset_id).size
        self.deleted.append(asset_id)

    def run(self, task_type: str) -> None:
        if task_type not in self.tasks:
            raise LookupError(f"Nexus has no {task_type} task")
        self.runs.append(task_type)
        if task_type == evict.ASSET_BLOB_CLEANUP_TASK:
            self.soft_deleted += self.unused
            self.unused = 0
        if task_type == evict.COMPACT_TASK:
            self.soft_deleted = 0


NEXUS_TASK_ORDER = (
    evict.CLEANUP_TASK,
    evict.ASSET_BLOB_CLEANUP_TASK,
    evict.COMPACT_TASK,
)


class _Body:
    def __init__(self, payload: object) -> None:
        self.payload = b"" if payload is None else json.dumps(payload).encode()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self.payload


class NexusHttp:
    def __init__(self, assets: dict[str, tuple[int, int]]) -> None:
        """
        Args:
            assets: size in bytes and day of the last download of every asset of the one proxy.
        """
        self.assets = dict(assets)
        self.unused = 0
        self.soft_deleted = 0
        self.last_run: dict[str, int] = {}
        self.deleted: list[str] = []
        self.calls: list[tuple[str, str]] = []

    def urlopen(self, request: object, timeout: float) -> _Body:
        url = urllib.parse.urlsplit(request.full_url)
        method = request.get_method()
        path = url.path.removeprefix("/service/rest")
        query = dict(urllib.parse.parse_qsl(url.query))
        self.calls.append((method, path))
        return _Body(self._answer(method, path, query))

    def _answer(self, method: str, path: str, query: dict[str, str]) -> object:
        parts = path.split("/")
        if method == "GET":
            return self._read(path, parts, query)
        if method == "DELETE" and parts[:3] == ["", "v1", "assets"] and len(parts) == 4:
            self.unused += self.assets.pop(parts[3])[0]
            self.deleted.append(parts[3])
            return None
        if (
            method == "POST"
            and parts[:3] == ["", "v1", "tasks"]
            and parts[4:] == ["run"]
        ):
            self._complete(parts[3])
            return None
        raise AssertionError(f"Nexus 3.91.1 has no route {method} {path} {query}")

    def _read(self, path: str, parts: list[str], query: dict[str, str]) -> object:
        if path == "/v1/blobstores":
            size = sum(size for size, _ in self.assets.values())
            used = size + self.unused + self.soft_deleted
            return [{"name": "default", "totalSizeInBytes": used}]
        if path == "/v1/repositories":
            return [{"name": "pypi", "type": "proxy"}, {"name": "all", "type": "group"}]
        if path == "/v1/assets" and query == {"repository": "pypi"}:
            items = [
                {
                    "id": asset_id,
                    "fileSize": size,
                    "lastDownloaded": f"2026-01-0{day}T00:00:00.000+00:00",
                    "blobCreated": "2025-12-01T00:00:00.000+00:00",
                }
                for asset_id, (size, day) in self.assets.items()
            ]
            return {"items": items, "continuationToken": None}
        if parts[:3] == ["", "v1", "tasks"]:
            return self._task(path, parts, query)
        raise AssertionError(f"Nexus 3.91.1 has no route GET {path} {query}")

    def _task(self, path: str, parts: list[str], query: dict[str, str]) -> object:
        if len(parts) == 3 and query.keys() == {"type"}:
            task = query["type"]
            items = [{"id": task, "lastRun": self.last_run.get(task)}]
            return {"items": items, "continuationToken": None}
        if len(parts) == 4:
            task = parts[3]
            return {
                "id": task,
                "currentState": "WAITING",
                "lastRun": self.last_run[task],
            }
        raise AssertionError(f"Nexus 3.91.1 has no route GET {path} {query}")

    def _complete(self, task: str) -> None:
        self.last_run[task] = self.last_run.get(task, 0) + 1
        if task == evict.ASSET_BLOB_CLEANUP_TASK:
            self.soft_deleted += self.unused
            self.unused = 0
        if task == evict.COMPACT_TASK:
            self.soft_deleted = 0


class TestNexusEviction(unittest.TestCase):
    def test_the_least_recently_downloaded_assets_go_until_the_compacted_store_fits(
        self,
    ) -> None:
        assets = [
            Asset(id=f"a{age}", size=100, used_at=NOW - age * DAY)
            for age in (1, 9, 3, 7, 5)
        ]
        store = FakeNexus(assets, 50, ALL_TASKS)
        before, after = evict.evict_package(store, 300)
        self.assertEqual(before, 550)
        self.assertLessEqual(after, 300)
        self.assertEqual(store.deleted, ["a9", "a7", "a5"])
        cycle = [evict.ASSET_BLOB_CLEANUP_TASK, evict.COMPACT_TASK]
        self.assertEqual(store.runs[:3], [evict.CLEANUP_TASK, *cycle])
        self.assertEqual(store.runs[-2:], cycle)

    def test_a_store_under_its_cap_after_the_age_cleanup_loses_nothing(self) -> None:
        store = FakeNexus([Asset(id="a", size=100, used_at=NOW)], 0, ALL_TASKS)
        self.assertEqual(evict.evict_package(store, 300), (100, 100))
        self.assertEqual(store.deleted, [])

    def test_the_eviction_reports_the_package_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = FakeNexus([Asset(id="a", size=100, used_at=NOW)], 0, ALL_TASKS)
            code, report = _run(
                _settings(Path(tmp), AMPLE, AMPLE, 0), FREE, False, store
            )
            self.assertEqual(code, 0)
            self.assertIn("package: blob store 100 -> 0 bytes, cap 0", report)
            self.assertEqual(store.deleted, ["a"])

    def test_a_store_without_its_compaction_task_fails_the_eviction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = FakeNexus(
                [Asset(id="a", size=100, used_at=NOW)],
                0,
                ALL_TASKS - {evict.COMPACT_TASK},
            )
            code, report = _run(
                _settings(Path(tmp), AMPLE, AMPLE, 0), FREE, False, store
            )
            self.assertEqual(code, 1)
            self.assertIn(f"package: Nexus has no {evict.COMPACT_TASK} task", report)

    def test_the_rest_client_uses_only_the_routes_of_the_pinned_nexus(self) -> None:
        nexus = NexusHttp({"old": (100, 1), "mid": (100, 2), "new": (100, 3)})
        client = NexusRest("http://nexus/service/rest", "admin", "pw", 0, 5)
        with patch("urllib.request.urlopen", nexus.urlopen):
            before, after = evict.evict_package(client, 150)
        self.assertEqual((before, after), (300, 100))
        self.assertEqual(nexus.deleted, ["old", "mid"])
        self.assertEqual(
            [path for method, path in nexus.calls if method == "POST"][:3],
            [f"/v1/tasks/{task}/run" for task in NEXUS_TASK_ORDER],
        )

    def test_the_client_needs_a_host_a_port_and_a_password(self) -> None:
        env = {
            "INFINITO_CACHE_PACKAGE_REST_HOST": " 127.0.0.1 ",
            "INFINITO_CACHE_PACKAGE_PORT": " 8081 ",
            "INFINITO_CACHE_PACKAGE_ADMIN_PASSWORD": " pw ",
        }
        with patch.object(NexusRest, "reachable", return_value=True):
            client = nexus_from_env(env, 0, 5)
            self.assertEqual(client.base, "http://127.0.0.1:8081/service/rest")
            self.assertEqual(client.headers, NexusRest("", "admin", "pw", 0, 5).headers)
            for key in env:
                for value in (None, "", "  "):
                    lacking = {k: v for k, v in env.items() if k != key}
                    if value is not None:
                        lacking[key] = value
                    with self.subTest(key=key, value=value):
                        self.assertIsNone(nexus_from_env(lacking, 0, 5))
        with patch.object(NexusRest, "reachable", return_value=False):
            self.assertIsNone(nexus_from_env(env, 0, 5))

    def test_a_store_left_above_its_cap_fails_the_eviction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = FakeNexus([], 100, ALL_TASKS)
            code, report = _run(
                _settings(Path(tmp), AMPLE, AMPLE, 0), FREE, False, store
            )
            self.assertEqual(code, 1)
            self.assertIn("package: blob store 100 -> 100 bytes, cap 0", report)


if __name__ == "__main__":
    unittest.main()
