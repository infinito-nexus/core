from __future__ import annotations

import base64
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from utils.cache.files import PROJECT_ROOT

PROGRAMS = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local/files/python"
CLEAN_UP = PROJECT_ROOT / "roles/sys-ctl-cln-bkps/files/python/script.py"
KUBECTL = Path(__file__).with_name("_kubectl.py")
HOST = Path(__file__).with_name("fixtures") / "host"
FULL_DISK = Path(__file__).with_name("_psutil.py")
FILES, SHOP, WIKI = "web-app-files", "web-app-shop", "web-app-wiki"
DATABASE = "database"
QUIET = {
    "left_out": [],
    "unsaved": [],
    "running": [],
    "databases": [],
    "central": [],
}


def deployment(name: str, *claims: str) -> dict[str, Any]:
    """
    Args:
        name: the name of the Deployment.
        claims: the claims its container mounts.
    """
    return {
        "metadata": {"name": name},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {"app": name}},
            "template": {
                "spec": {
                    "containers": [
                        {
                            "name": name,
                            "securityContext": {"runAsUser": 1000},
                            "volumeMounts": [
                                {"name": claim, "mountPath": f"/volumes/{claim}"}
                                for claim in claims
                            ],
                        }
                    ],
                    "volumes": [
                        {"name": claim, "persistentVolumeClaim": {"claimName": claim}}
                        for claim in claims
                    ],
                }
            },
        },
    }


def is_running(process: int) -> bool:
    try:
        state = Path(
            f"/proc/{process}/stat"
        ).read_text()  # nocheck: cache-read  changes meanwhile
    except OSError:
        return False
    return state.rpartition(")")[2].split()[0] != "Z"


def end_process(process: int) -> None:
    if is_running(process):
        os.kill(process, signal.SIGKILL)


def with_database(engine: str) -> dict[str, Any]:
    entry = {"service": DATABASE, "engine": engine, "claim": DATABASE}
    return {**QUIET, "databases": [entry]}


class BackupCase(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.addCleanup(os.umask, os.umask(0o022))
        self.root = Path(scratch.name)
        self.backups = self.root / "backups"
        self.backups.mkdir()
        library = self.root / "library"
        library.mkdir()
        (library / "psutil.py").symlink_to(FULL_DISK)
        self.libraries = f"{PROJECT_ROOT}:{library}"
        self.apps: dict[str, Any] = {
            FILES: QUIET,
            SHOP: with_database("postgres"),
            WIKI: with_database("mariadb"),
        }
        self.write_cluster(
            {
                FILES: {
                    "deployments": [deployment("files", "data")],
                    "claims": ["data"],
                },
                SHOP: {
                    "deployments": [
                        deployment("shop", "uploads"),
                        deployment(DATABASE, DATABASE),
                    ],
                    "claims": ["uploads", DATABASE],
                },
                WIKI: {
                    "deployments": [deployment(DATABASE, DATABASE)],
                    "claims": [DATABASE],
                },
            }
        )
        (self.root / "databases").mkdir()
        self.fill("first")

    def write_cluster(self, cluster: dict[str, Any]) -> None:
        for role, space in cluster.items():
            space.setdefault("pods", [])
            for claim in space["claims"]:
                self.volume(role, claim).mkdir(parents=True, exist_ok=True)
        (self.root / "cluster.json").write_text(json.dumps(cluster))

    def read_cluster(self) -> dict[str, Any]:
        path = self.root / "cluster.json"
        return json.loads(path.read_text())  # nocheck: cache-read  own file

    def change(self, role: str, **fields: Any) -> None:
        cluster = self.read_cluster()
        cluster[role].update(fields)
        self.write_cluster(cluster)

    def volume(self, role: str, claim: str) -> Path:
        return self.root / "volumes" / role / claim

    def database(self, role: str) -> Path:
        return self.root / "databases" / role

    def fill(self, word: str) -> None:
        for path in (
            self.volume(FILES, "data") / "deep" / "marker",
            self.volume(SHOP, "uploads") / "marker",
            self.database(SHOP),
            self.database(WIKI),
        ):
            path.parent.mkdir(exist_ok=True)
            path.write_text(f"{word}\n")

    @staticmethod
    def word(path: Path) -> str:
        return path.read_text().strip()  # nocheck: cache-read  own file

    def markers(self) -> set[str]:
        return {
            self.word(path)
            for path in (
                self.volume(FILES, "data") / "deep" / "marker",
                self.volume(SHOP, "uploads") / "marker",
                self.database(SHOP),
                self.database(WIKI),
            )
        }

    def settings(self, **more: Any) -> Path:
        path = self.root / "settings.json"
        document = {
            "kubectl": [sys.executable, str(KUBECTL), str(self.root)],
            "image": "busybox:1",
            "backups": str(self.backups),
            "repository": "backup-kubernetes-to-local",
            "reserve_percent": 0,
            "answer_seconds": 30,
            "start_seconds": 1,
            "copy_seconds": 60,
            "pod_resources": {},
            "apps": self.apps,
            **more,
        }
        path.write_text(json.dumps(document))
        return path

    def command(self, *more: str, **settings: Any) -> list[str]:
        script = str(PROGRAMS / "script.py")
        return [sys.executable, script, str(self.settings(**settings)), *more]

    def run_program(self, command: list[str], **variables: str) -> tuple[int, str]:
        done = subprocess.run(
            command,
            env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT), **variables},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        return done.returncode, done.stdout

    def back_up(self, *more: str, **settings: Any) -> tuple[int, str]:
        return self.run_program(self.command(*more, **settings))

    def recover(self, generation: Path, *more: str) -> tuple[int, str]:
        return self.recover_after_a_backup(generation, *more, "--no-safety-backup")

    def recover_after_a_backup(self, generation: Path, *more: str) -> tuple[int, str]:
        """
        Args:
            generation: the backup to bring back.
            more: roles and options.
        """
        return self.recover_beside(self.command(), generation, *more)

    def recovery(self, generation: Path, *more: str) -> list[str]:
        script = str(PROGRAMS / "recover.py")
        return [sys.executable, script, str(self.settings()), str(generation), *more]

    def recover_beside(
        self, program: list[str], generation: Path, *more: str
    ) -> tuple[int, str]:
        """
        Args:
            program: what the unit runs before anything is replaced.
            generation: the backup to bring back.
            more: roles and options.
        """
        return self.run_program(
            self.recovery(generation, *more),
            PATH=f"{HOST}:{os.environ['PATH']}",
            PYTHONPATH=self.libraries,
            UNIT="svc-bkp-kubernetes-2-local.demo.service",
            PROGRAM=" ".join(program),
        )

    def cleaning(self) -> list[str]:
        """
        Returns:
            The command that deletes old backups. The disk of the test stays
            full, so it deletes every one it may.
        """
        limits = ["--maximum-backup-size-percent", "0"]
        limits += ["--maximum-percent-with-spared", "0"]
        given = [*limits, "--backups-folder-path", str(self.backups)]
        return [sys.executable, str(CLEAN_UP), *given]

    def clean_up(self) -> None:
        code, said = self.run_program(self.cleaning(), PYTHONPATH=self.libraries)
        self.assertEqual(code, 0, said)

    def await_call(self, line: str, seen: int) -> None:
        """
        Args:
            line: the change to the cluster that a program makes meanwhile.
            seen: how many changes are older than that program.
        """
        end = time.monotonic() + 30
        while not (self.root / "calls").exists() or line not in self.calls()[seen:]:
            self.assertLess(time.monotonic(), end, f"nobody did: {line}")
            time.sleep(0.1)

    def stuck_dump(self) -> int:
        """
        Returns:
            The process of the dump that ``stuck_in`` leaves without an end. It
            is gone after the test.
        """
        path = self.root / "dumping"
        end = time.monotonic() + 30
        while not path.exists() or not self.word(path):
            self.assertLess(time.monotonic(), end, "no dump began")
            time.sleep(0.1)
        process = int(self.word(path))
        path.unlink()
        self.addCleanup(end_process, process)
        return process

    def assert_ended(self, process: int) -> None:
        """
        Args:
            process: a program whose caller is gone.
        """
        end = time.monotonic() + 10
        while is_running(process):
            self.assertLess(time.monotonic(), end, "it goes on without its caller")
            time.sleep(0.1)

    def give_token(self, seconds: int) -> None:
        """
        Args:
            seconds: how long the account is still valid.
        """
        claims = json.dumps({"exp": int(time.time()) + seconds}).encode()
        body = base64.urlsafe_b64encode(claims).decode().rstrip("=")
        (self.root / "token").write_text(f"e30.{body}.sum")

    def saved(self) -> list[Path]:
        return sorted(self.backups.glob("*/backup-kubernetes-to-local/[0-9]*"))

    def unfinished(self) -> list[Path]:
        return list(self.backups.glob("*/backup-kubernetes-to-local/.*"))

    def generation(self, **settings: Any) -> Path:
        """
        Args:
            settings: what this backup has other than the rest.

        Returns:
            A new finished generation, made a second after the one before.
        """
        time.sleep(1)
        code, said = self.back_up(**settings)
        self.assertEqual(code, 0, said)
        return self.saved()[-1]

    def calls(self) -> list[str]:
        path = self.root / "calls"
        return path.read_text().splitlines()  # nocheck: cache-read  own file

    def assert_everything_runs(self) -> None:
        for role, space in self.read_cluster().items():
            for item in space["deployments"]:
                with self.subTest(role=role, name=item["metadata"]["name"]):
                    self.assertEqual(item["spec"]["replicas"], 1)
                    self.assertFalse(item["metadata"].get("annotations"))


def fingerprint(folder: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):  # nocheck: project-walk  folder of the test
        state = path.lstat()
        fields = (state.st_mode, state.st_uid, state.st_mtime_ns, state.st_size)
        digest.update(f"{path} {fields}".encode())
        if path.is_file():
            with path.open("rb") as content:
                digest.update(hashlib.file_digest(content, "sha256").digest())
    return digest.hexdigest()
