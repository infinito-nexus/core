from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import signal
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
from utils.cache.files import read_text

if TYPE_CHECKING:
    from collections.abc import Callable

SCRIPT = PROJECT_ROOT / "roles/svc-registry-cache/tests/e2e/cli/vendor_hit.py"
IMAGE = "ghcr.io/jwilder/dockerize"
OTHER_IMAGE = "quay.io/oauth2-proxy/oauth2-proxy"
INDEX = "sha256:" + "1" * 64
MANIFEST = "sha256:" + "2" * 64
LAYER = "sha256:" + "3" * 64
PAYLOAD = b"layer"
REPOSITORY = "jwilder/dockerize"
TAG = "manifests/v0.17.1"
COPY = f"http://127.0.0.1:5000/v2/{REPOSITORY}/"
ENTRY = {"image": IMAGE, "version": "v0.17.1", "digest": INDEX}
ENV = {
    "REGISTRY_CACHE_TEST_DATA_TARGET": "/data",
    "REGISTRY_CACHE_TEST_FRONT": "192.168.205.1:5002",
    "REGISTRY_CACHE_TEST_FRONT_CONTAINER": "front",
    "REGISTRY_CACHE_TEST_IMAGES": json.dumps([ENTRY]),
    "REGISTRY_CACHE_TEST_TIMEOUT": "0",
    "REGISTRY_CACHE_TEST_VENDOR_PORT": "5000",
    "REGISTRY_CACHE_TEST_VENDOR_SERVICES": json.dumps({"ghcr.io": "vendor-ghcr-io"}),
}
LIVE = {
    "Cmd": ["/entrypoint.sh", "/config.yml"],
    "Entrypoint": ["/with-ca-trust.sh"],
    "Env": ["REGISTRY_PROXY_TTL=720h"],
    "Image": "registry:3",
}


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


class _Engine:
    """Args:
    cache: the storage of the one vendor cache.
    lost: what the copy of that cache does not serve.
    faults: what happens during a command, by its name.
    """

    def __init__(
        self, cache: _Cache, lost: str | None, faults: dict[str, Callable[[], None]]
    ) -> None:
        self.cache = cache
        self.lost = lost
        self.faults = faults
        self.commands: list[list[str]] = []
        self.served: set[str] = set()
        mounts = [{"Destination": "/data", "Source": str(cache.root)}]
        self.answers = {
            "create": "copy\n",
            "logs": "\n".join(_pull_log(IMAGE, 200)),
            "ps": "live\n",
            "{{json .Config}}": json.dumps(LIVE),
            "{{json .Mounts}}": json.dumps(mounts),
            "{{.State.Status}} {{.State.ExitCode}}": "exited 2\n",
        }

    def run(self, argv: list[str], **_options: object) -> SimpleNamespace:
        command = argv[1:]
        name, reference = command[0], command[-1]
        self.commands.append(command)
        if name in self.faults:
            self.faults[name]()
        if name == "exec":
            served = reference.removeprefix(COPY) in self.served - {self.lost}
            return SimpleNamespace(returncode=int(not served))
        if name == "pull":
            self.pull(reference)
        if name in ("pull", "rm", "rmi", "start"):
            return SimpleNamespace(stdout="", stderr="")
        key = command[2] if name == "inspect" else name
        return SimpleNamespace(stdout=self.answers[key], stderr="")

    def created(self) -> tuple[str, list[str]]:
        """Returns:
        The name of the one copy and the rest of its create command.
        """
        (command,) = [c for c in self.commands if c[0] == "create"]
        at = command.index("--name")
        return command[at + 1], command[:at] + command[at + 2 :]

    def pull(self, reference: str) -> None:
        if "@" not in reference:
            self.served.add(TAG)
            return
        self.served |= {f"manifests/{INDEX}", f"manifests/{MANIFEST}", f"blobs/{LAYER}"}
        for digest in (INDEX, MANIFEST, LAYER):
            if not self.cache.path(digest).exists():
                self.cache.store(digest)


def _refuse() -> None:
    raise VENDOR_HIT.subprocess.CalledProcessError(1, ["container"], "", "refused")


def _hang() -> None:
    raise VENDOR_HIT.subprocess.TimeoutExpired(["container"], 1)


def _stop() -> None:
    signal.raise_signal(signal.SIGTERM)


class TestOutage(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = _Cache(Path(tmp.name))
        sleep = unittest.mock.patch.object(VENDOR_HIT.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def _engine(self, lost: str | None = None, **faults: Callable[[], None]) -> _Engine:
        engine = _Engine(self.cache, lost, faults)
        run = unittest.mock.patch.object(VENDOR_HIT.subprocess, "run", engine.run)
        run.start()
        self.addCleanup(run.stop)
        return engine

    def test_an_image_the_copy_serves_completely_is_a_hit(self) -> None:
        self._engine()

        self.assertEqual(VENDOR_HIT.prove(ENTRY, ENV), ([], 1))

    def test_a_part_the_copy_does_not_serve_is_a_miss(self) -> None:
        parts = (TAG, f"manifests/{INDEX}", f"manifests/{MANIFEST}", f"blobs/{LAYER}")
        for part in parts:
            with self.subTest(part=part):
                self._engine(lost=part)

                found, _ = VENDOR_HIT.prove(ENTRY, ENV)

                self.assertEqual(len(found), 1)
                self.assertIn(f"{REPOSITORY}/{part} (exited 2)", found[0])

    def test_the_copy_runs_the_live_command_without_a_network_on_read_only_storage(
        self,
    ) -> None:
        engine = self._engine()

        VENDOR_HIT.prove(ENTRY, ENV)

        _, command = engine.created()
        self.assertEqual(
            " ".join(command),
            "create --network none --volumes-from=live:ro "
            "--env REGISTRY_PROXY_TTL=720h --entrypoint /with-ca-trust.sh "
            "registry:3 /entrypoint.sh /config.yml",
        )

    def test_a_copy_that_cannot_start_is_removed(self) -> None:
        engine = self._engine(start=_refuse)

        with self.assertRaises(VENDOR_HIT.subprocess.CalledProcessError):
            VENDOR_HIT.prove(ENTRY, ENV)

        name, _ = engine.created()
        self.assertEqual(engine.commands[-1], ["rm", "--force", name])

    def test_two_copies_never_share_a_name(self) -> None:
        names = set()
        for _ in range(2):
            engine = self._engine()
            VENDOR_HIT.prove(ENTRY, ENV)
            names.add(engine.created()[0])

        self.assertEqual(len(names), 2)

    def test_an_answer_that_hangs_is_a_miss_and_the_copy_is_removed(self) -> None:
        engine = self._engine(exec=_hang)

        found, _ = VENDOR_HIT.prove(ENTRY, ENV)

        self.assertEqual(len(found), 4)
        name, _ = engine.created()
        self.assertEqual(engine.commands[-1], ["rm", "--force", name])

    def test_a_refused_copy_is_reported_without_its_environment(self) -> None:
        (setting,) = LIVE["Env"]
        refused = VENDOR_HIT.subprocess.CalledProcessError(
            1, ["container", "create", "--env", setting], "", "refused"
        )
        self._engine(create=unittest.mock.Mock(side_effect=refused))
        before = signal.signal(signal.SIGTERM, signal.SIG_IGN)
        self.addCleanup(signal.signal, signal.SIGTERM, before)

        with (
            unittest.mock.patch.dict(VENDOR_HIT.os.environ, ENV),
            contextlib.redirect_stdout(io.StringIO()) as printed,
        ):
            self.assertEqual(VENDOR_HIT.main(), 1)

        self.assertIn("container create: refused", printed.getvalue())
        self.assertNotIn(setting, printed.getvalue())

    def test_the_copy_is_removed_when_the_harness_stops_the_test(self) -> None:
        engine = self._engine(exec=_stop)
        before = signal.signal(signal.SIGTERM, signal.SIG_IGN)
        self.addCleanup(signal.signal, signal.SIGTERM, before)

        with (
            unittest.mock.patch.dict(VENDOR_HIT.os.environ, ENV),
            self.assertRaises(SystemExit) as stopped,
        ):
            VENDOR_HIT.main()

        self.assertEqual(stopped.exception.code, 128 + signal.SIGTERM)
        name, _ = engine.created()
        self.assertEqual(engine.commands[-1], ["rm", "--force", name])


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
