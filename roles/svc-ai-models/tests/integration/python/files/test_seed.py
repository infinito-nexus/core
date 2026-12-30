# covers: roles/svc-ai-models/files/python/seed.py roles/svc-ai-models/library/artefact_store.py utils/kubernetes/storage.py roles/svc-ai-models/tests/integration/python/files/test_seed.py
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from utils import PROJECT_ROOT
from utils.kubernetes.storage import SEED, fill_volumes

ROLE = PROJECT_ROOT / "roles" / "svc-ai-models"
PROGRAMS = (ROLE / "files/python/seed.py", ROLE / "library/artefact_store.py")
BODY = b"pinned model weights" * 1000
SECONDS = 30


class _Upstream(ThreadingHTTPServer):
    """
    Args:
        body: what every request gets.
    """

    daemon_threads = True

    def __init__(self, body: bytes) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.body, self.sent, self.hang = body, len(body), False
        self.asked: list[str] = []
        self.half = threading.Event()
        self.released = threading.Event()


class _Handler(BaseHTTPRequestHandler):
    server: _Upstream

    def do_GET(self) -> None:
        self.server.asked.append(self.path)
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.server.body)))
        self.end_headers()
        self.wfile.write(self.server.body[: self.server.sent])
        self.wfile.flush()
        self.server.half.set()
        if self.server.hang:
            self.server.released.wait(SECONDS)

    def log_message(self, *_args: object) -> None:
        return


class TestSeed(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.volume = Path(scratch.name) / "models"
        self.volume.mkdir()
        self.upstream = _Upstream(BODY)
        threading.Thread(target=self.upstream.serve_forever, daemon=True).start()
        self.addCleanup(self.upstream.server_close)
        self.addCleanup(self.upstream.shutdown)
        self.addCleanup(self.upstream.released.set)

    def record(self, name: str) -> dict:
        body = self.upstream.body
        path = f"/org/repo/resolve/0123/{name}"
        return {
            "name": name,
            "url": f"http://127.0.0.1:{self.upstream.server_port}{path}",
            "sha256": hashlib.sha256(body).hexdigest(),
            "bytes": len(body),
            "tree": f"tree/hub{path}",
        }

    def step(self, *records: dict) -> list[str]:
        folder = Path(f"{self.volume}{SEED}")
        shutil.rmtree(folder, ignore_errors=True)
        (folder / "..first").mkdir(parents=True)
        (folder / "..data").symlink_to("..first")
        wanted = {"artefacts": records, "timeout": SECONDS}
        (folder / "..first" / "models.json").write_text(json.dumps(wanted))
        for program in PROGRAMS:
            shutil.copy(program, folder / "..first")
        for name in ("models.json", *(program.name for program in PROGRAMS)):
            (folder / name).symlink_to(f"..data/{name}")
        (step,) = fill_volumes(
            {
                "image": "app:1",
                "resources": {},
                "securityContext": {},
                "volumeMounts": [
                    {"name": "models", "mountPath": str(self.volume), "readOnly": True},
                    {"name": "seed", "mountPath": str(folder), "readOnly": True},
                ],
            },
            [{"name": "models", "persistentVolumeClaim": {"claimName": "models"}}],
        )
        return step["command"]

    def run_step(self, *records: dict) -> subprocess.CompletedProcess:
        return subprocess.run(
            self.step(*records),
            capture_output=True,
            text=True,
            check=False,
            timeout=SECONDS,
        )

    def held(self) -> list[str]:
        return sorted(entry.name for entry in self.volume.iterdir())

    def test_the_first_start_fills_the_volume_and_proves_the_file(self) -> None:
        record = self.record("model.bin")
        done = self.run_step(record)
        self.assertEqual(done.returncode, 0, done.stderr)
        app = self.volume / record["tree"]
        body = app.read_bytes()  # nocheck: cache-read  own file
        self.assertEqual(hashlib.sha256(body).hexdigest(), record["sha256"])
        self.assertEqual(app.stat().st_mode & 0o222, 0)
        self.assertEqual(self.held(), sorted([record["sha256"], "tree"]))

    def test_the_second_start_downloads_nothing(self) -> None:
        record = self.record("model.bin")
        self.run_step(record)
        done = self.run_step(record)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["held"], ["model.bin"])
        self.assertEqual(len(self.upstream.asked), 1)

    def test_a_wrong_checksum_stops_the_start_and_names_the_file(self) -> None:
        record = self.record("model.bin")
        self.upstream.body = b"x" * len(BODY)
        done = self.run_step(record)
        self.assertNotEqual(done.returncode, 0)
        self.assertRegex(done.stderr, "artefact model.bin: .* hashes to")
        self.assertEqual(self.held(), [])

    def test_a_download_that_breaks_off_leaves_nothing(self) -> None:
        self.upstream.sent = len(BODY) // 2
        done = self.run_step(self.record("model.bin"))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("artefact model.bin: ", done.stderr)
        self.assertEqual(self.held(), [])

    def test_a_step_killed_during_a_download_starts_it_anew(self) -> None:
        self.upstream.sent, self.upstream.hang = len(BODY) // 2, True
        record = self.record("model.bin")
        killed = subprocess.Popen(self.step(record))
        self.assertTrue(self.upstream.half.wait(SECONDS))
        killed.kill()
        killed.wait(SECONDS)
        self.assertNotIn(record["sha256"], self.held())
        self.upstream.sent, self.upstream.hang = len(BODY), False
        done = self.run_step(record)
        self.assertEqual(done.returncode, 0, done.stderr)
        body = (self.volume / record["tree"]).read_bytes()  # nocheck: cache-read  own
        self.assertEqual(body, BODY)

    def test_only_a_file_whose_content_changed_is_fetched_again(self) -> None:
        record = self.record("model.bin")
        self.run_step(record)
        held = self.volume / record["sha256"]
        held.chmod(0o664)
        self.assertEqual(self.run_step(record).returncode, 0)
        self.assertEqual(len(self.upstream.asked), 1)
        held.write_bytes(bytes(len(BODY)))
        held.chmod(0o444)
        done = self.run_step(record)
        self.assertEqual(json.loads(done.stdout)["fetched"], ["model.bin"])
        self.assertEqual(held.read_bytes(), BODY)  # nocheck: cache-read  own file

    def test_a_new_model_takes_the_place_of_the_old_one(self) -> None:
        old, other = self.record("old.bin"), self.volume / "own"
        self.run_step(old)
        other.write_text("kept")
        self.upstream.body = BODY + b"new"
        self.upstream.sent = len(self.upstream.body)
        new = self.record("new.bin")
        done = self.run_step(new)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.held(), sorted([new["sha256"], "own", "tree"]))


if __name__ == "__main__":
    unittest.main()
