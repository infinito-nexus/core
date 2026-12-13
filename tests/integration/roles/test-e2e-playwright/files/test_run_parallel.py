import fcntl
import importlib
import itertools
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from . import PROJECT_ROOT

_unit = importlib.import_module(
    "tests.unit.python.roles.test-e2e-playwright.files.test_run_parallel"
)
FakeHost = _unit.FakeHost
rp = _unit.rp

ANNOUNCE_TIMEOUT = 20


class TestSchedulerSigterm(unittest.TestCase):
    SCHEDULER = (
        PROJECT_ROOT / "roles" / "test-e2e-playwright" / "files" / "run_parallel.py"
    )

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="run_parallel_")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.jobs = self.root / "jobs"
        self.jobs.mkdir()
        self.trace = self.root / "trace.log"
        self.tor_lock = self.root / "tor.lock"

    def _job(self, job_id, seconds):
        script = (
            "import sys,time;"
            f"open({str(self.trace)!r},'a').write('start {job_id} %f\\n' % time.time());"
            f"time.sleep({seconds});"
            f"open({str(self.trace)!r},'a').write('end {job_id} %f\\n' % time.time());"
            f"print('out-{job_id}');print('err-{job_id}',file=sys.stderr)"
        )
        spec = {
            "id": job_id,
            "argv": [sys.executable, "-c", script],
            "env": {"PLAYWRIGHT_TEST_MARKER": job_id},
            "timeout": 60,
            "after": [],
            "tor": False,
            "workers": 1,
            "memory_mb": 1536,
            "stop": [
                sys.executable,
                "-c",
                f"open({str(self.root / ('stopped-' + job_id))!r},'w').write('x')",
            ],
            "meta": {"reports_dir": f"/reports/{job_id}"},
        }
        (self.jobs / f"0-{job_id}.job.json").write_text(json.dumps(spec))

    def _scheduler(self) -> subprocess.Popen:
        return subprocess.Popen(
            [
                sys.executable,
                str(self.SCHEDULER),
                str(self.jobs),
                "2",
                "0.05",
                "36",
                "0.5",
                "0",
                str(self.tor_lock),
                "3",
            ],
            env=os.environ.copy(),
        )

    def test_sigterm_to_the_scheduler_stops_its_containers(self):
        self._job("long", 30)
        proc = self._scheduler()
        deadline = time.monotonic() + 10
        while not self.trace.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(timeout=30), 128 + signal.SIGTERM)
        self.assertTrue((self.root / "stopped-long").exists())


class TestTorRecreateWaitsForOnionRuns(unittest.TestCase):
    SCRIPT = (
        PROJECT_ROOT
        / "roles"
        / "test-e2e-playwright"
        / "files"
        / "wait_onion_reachable.sh"
    )

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="tor_lock_")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.marker = self.root / "recreated"
        self.lock = self.root / "tor.lock"
        self.pending = self.root / "tor.lock.recreate-pending"
        self.stub(
            "#!/usr/bin/env python3\n"
            "import fcntl, json, os, sys, time\n"
            "if sys.argv[2:3] == ['update']:\n"
            "    held = None\n"
            f"    if os.path.exists({str(self.lock)!r}):\n"
            f"        fd = os.open({str(self.lock)!r}, os.O_RDONLY)\n"
            "        try:\n"
            "            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)\n"
            "            held = False\n"
            "        except BlockingIOError:\n"
            "            held = True\n"
            f"    with open({str(self.marker)!r}, 'w') as out:\n"
            "        json.dump({'at': time.time(), 'argv': sys.argv[1:], 'held': held}, out)\n"
        )

    def stub(self, text: str) -> None:
        """Put a ``docker`` stub first on the script's PATH.

        Args:
            text: the stub's source.
        """
        (self.bin / "docker").write_text(text)
        (self.bin / "docker").chmod(0o755)

    def start(self, lock: str, wait: int) -> subprocess.Popen:
        """Start the recreate script.

        Args:
            lock: the Tor lock argument, empty for the serial run.
            wait: seconds the script waits for the exclusive lock.

        Returns:
            The running script.
        """
        return subprocess.Popen(
            ["bash", str(self.SCRIPT), str(self.root), lock, str(wait)],
            env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}"},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def recreated(self) -> dict | None:
        """Read what the docker stub saw when the script recreated Tor.

        Returns:
            The time, the argv and whether the Tor lock was held exclusively,
            None when Tor was not recreated.
        """
        if not self.marker.exists():
            return None
        return json.loads(self.marker.read_text())  # nocheck: cache-read

    def announced(self, proc: subprocess.Popen) -> bool:
        """Wait until the script marks the recreate pending.

        Args:
            proc: the running script.

        Returns:
            Whether the pending marker appeared before the script ended or
            ANNOUNCE_TIMEOUT seconds passed.
        """
        deadline = time.monotonic() + ANNOUNCE_TIMEOUT
        while proc.poll() is None and time.monotonic() < deadline:
            if self.pending.exists():
                return True
            time.sleep(0.01)
        return self.pending.exists()

    def run_script(
        self, hold: float, wait: int
    ) -> tuple[dict | None, float, int, str, bool]:
        """Run the script in the parallel mode while a reader holds the Tor lock.

        Args:
            hold: seconds the shared lock stays held after the script marked
                the recreate pending, the moment it starts to wait.
            wait: seconds the script waits for the exclusive lock.

        Returns:
            What the docker stub saw (None when Tor was not recreated), the
            release time, the exit code, stderr, and whether the pending
            marker appeared while the script waited.
        """
        reader = os.open(self.lock, os.O_RDONLY | os.O_CREAT, 0o600)
        fcntl.flock(reader, fcntl.LOCK_SH)
        proc = self.start(str(self.lock), wait)
        announced = self.announced(proc)
        time.sleep(hold)
        released = time.time()
        fcntl.flock(reader, fcntl.LOCK_UN)
        os.close(reader)
        _, stderr = proc.communicate(timeout=20)
        return self.recreated(), released, proc.returncode, stderr, announced

    def test_the_recreate_waits_until_the_onion_run_releases_tor(self):
        seen, released, rc, _, announced = self.run_script(hold=3.0, wait=10)
        self.assertEqual(rc, 0)
        self.assertTrue(announced)
        self.assertGreaterEqual(seen["at"], released)
        self.assertEqual(seen["argv"], ["service", "update", "--force", "tor_tor"])
        self.assertTrue(seen["held"])
        self.assertTrue(self.pending.exists())

    def test_onion_runs_outlasting_the_wait_skip_the_recreate(self):
        seen, _, rc, stderr, announced = self.run_script(hold=6.0, wait=3)
        self.assertIsNone(seen)
        self.assertEqual(rc, 75)
        self.assertTrue(announced)
        self.assertIn("skipped recreating Tor: onion Playwright runs held", stderr)
        self.assertFalse(self.pending.exists())

    def test_the_serial_run_recreates_at_once_without_touching_the_lock(self):
        began = time.time()
        proc = self.start("", 600)
        stdout, _ = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0)
        seen = self.recreated()
        self.assertLess(seen["at"] - began, 2)
        self.assertIsNone(seen["held"])
        self.assertIn("recreating Tor for fresh circuits", stdout)
        self.assertNotIn("waiting up to", stdout)
        self.assertFalse(self.lock.exists())
        self.assertFalse(self.pending.exists())

    def test_a_failed_recreate_exits_with_neither_success_nor_skip(self):
        self.stub('#!/bin/sh\n[ "$2" = update ] && exit 3\nexit 0\n')
        proc = self.start("", 600)
        proc.communicate(timeout=20)
        self.assertNotIn(proc.returncode, (0, 75))


class TestRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="run_parallel_")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.jobs = self.root / "jobs"
        self.jobs.mkdir()
        self.trace = self.root / "trace.log"
        self.host = FakeHost(self.root)
        self.tor_lock = self.root / "tor.lock"

    def _job(
        self,
        index,
        job_id,
        seconds,
        *,
        rc=0,
        after=(),
        timeout=60,
        tor=False,
        name=None,
        until=None,
    ):
        wait = (
            f"\nwhile 'start {until} ' not in open({str(self.trace)!r}).read(): time.sleep(0.01)\n"
            if until
            else ""
        )
        script = (
            "import sys,time;"
            f"open({str(self.trace)!r},'a').write('start {job_id} %f\\n' % time.time());"
            f"{wait}"
            f"time.sleep({seconds});"
            f"open({str(self.trace)!r},'a').write('end {job_id} %f\\n' % time.time());"
            f"print('out-{job_id}');print('err-{job_id}',file=sys.stderr);sys.exit({rc})"
        )
        spec = {
            "id": job_id,
            "argv": [sys.executable, "-c", script],
            "env": {"PLAYWRIGHT_TEST_MARKER": job_id},
            "timeout": timeout,
            "after": list(after),
            "tor": tor,
            "workers": 1,
            "memory_mb": 1536,
            "stop": [
                sys.executable,
                "-c",
                f"open({str(self.root / ('stopped-' + job_id))!r},'w').write('x')",
            ],
            "meta": {"reports_dir": f"/reports/{job_id}"},
        }
        (self.jobs / (name or f"{index}-{job_id}.job.json")).write_text(
            json.dumps(spec)
        )

    def _run(self, cap, poll=0.05, onion_cap=3):
        return rp.run(
            self.jobs,
            cap,
            poll,
            self.host.gate(),
            rp.TorReaders(self.tor_lock, onion_cap),
        )

    def _result(self, job_id):
        text = (self.jobs / f"{job_id}.result.json").read_text()  # nocheck: cache-read
        return json.loads(text)

    def _trace(self):
        text = self.trace.read_text()  # nocheck: cache-read
        return [line.split() for line in text.splitlines()]

    def _stamps(self, kind, job_id):
        return [
            float(stamp)
            for event, name, stamp in self._trace()
            if [event, name] == [kind, job_id]
        ]

    def _peak(self):
        live, peak = 0, 0
        events = sorted(
            (float(stamp), 1 if kind == "start" else -1)
            for kind, _, stamp in self._trace()
        )
        for _, delta in events:
            live += delta
            peak = max(peak, live)
        return peak

    def test_jobs_run_concurrently_within_the_cap_and_keep_their_own_results(self):
        self._job(0, "head", 0.3)
        for index, name in enumerate(["a", "b", "c", "d"], start=1):
            self._job(
                index,
                name,
                0.6,
                rc=1 if name == "b" else 0,
                after=["head"],
                timeout=10,
                until={"a": "b", "b": "a"}.get(name),
            )
        (self.jobs / rp.SEALED).touch()
        self.assertEqual(self._run(2), 0)
        self.assertEqual(self._peak(), 2)
        self.assertEqual(self._result("b")["rc"], 1)
        for name in ("head", "a", "c", "d"):
            self.assertEqual(self._result(name)["rc"], 0)
            self.assertEqual(self._result(name)["stdout"].strip(), f"out-{name}")
            self.assertEqual(self._result(name)["stderr"].strip(), f"err-{name}")
            self.assertEqual(
                self._result(name)["meta"], {"reports_dir": f"/reports/{name}"}
            )
        head_end = self._stamps("end", "head")[0]
        for name in ("a", "b", "c", "d"):
            self.assertGreaterEqual(self._stamps("start", name)[0], head_end)

    def test_a_hot_host_runs_the_round_serially(self):
        self.host.set(cpu_avg10=80.0, mem_available_mb=8192)
        for index, name in enumerate(["a", "b", "c"]):
            self._job(index, name, 0.2)
        (self.jobs / rp.SEALED).touch()
        self.assertEqual(self._run(3), 0)
        self.assertEqual(self._peak(), 1)

    def test_a_timeout_kills_only_its_own_job_and_says_so_in_stderr(self):
        self._job(0, "slow", 30, timeout=0.5)
        self._job(1, "fast", 0.2)
        (self.jobs / rp.SEALED).touch()
        self.assertEqual(self._run(2), 0)
        slow = self._result("slow")
        self.assertTrue(slow["timed_out"])
        self.assertNotIn("rc", slow)
        self.assertIn("timeout", slow["msg"])
        self.assertIn(slow["msg"], slow["stderr"])
        self.assertTrue((self.root / "stopped-slow").exists())
        self.assertEqual(self._result("fast")["rc"], 0)

    def test_jobs_streamed_before_the_seal_are_all_run(self):
        self._job(0, "first", 0.2)
        runner = threading.Thread(target=self._run, args=(3,))
        runner.start()
        time.sleep(0.4)
        self._job(1, "second", 0.1)
        (self.jobs / rp.SEALED).touch()
        runner.join(timeout=10)
        self.assertFalse(runner.is_alive())
        self.assertEqual(self._result("first")["rc"], 0)
        self.assertEqual(self._result("second")["rc"], 0)

    def test_the_temp_file_ansible_copy_writes_is_ignored(self):
        self._job(0, "a", 0.1)
        self._job(1, "b", 0.1, name=".ansible_tmpk3j2x11-b.job.json")
        (self.jobs / ".ansible_tmpq9z").write_text("{")
        (self.jobs / rp.SEALED).touch()
        self.assertEqual(self._run(2), 0)
        self.assertEqual(self._result("a")["rc"], 0)
        self.assertFalse((self.jobs / "b.result.json").exists())

    def test_a_freed_slot_is_refilled_without_waiting_a_poll(self):
        self._job(0, "a", 0.2)
        self._job(1, "b", 0.1, after=["a"])
        (self.jobs / rp.SEALED).touch()
        self.assertEqual(self._run(1, poll=30.0), 0)
        self.assertLess(
            self._stamps("start", "b")[0] - self._stamps("end", "a")[0], 15.0
        )

    def test_a_scheduler_crash_stops_every_running_container(self):
        self._job(0, "long", 30)
        runner_error = []

        def drive():
            try:
                self._run(2)
            except Exception as exc:
                runner_error.append(exc)

        runner = threading.Thread(target=drive)
        runner.start()
        deadline = time.monotonic() + 5
        while not self.trace.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        (self.jobs / "1-broken.job.json").write_text("{not json")
        runner.join(timeout=30)
        self.assertFalse(runner.is_alive())
        self.assertEqual(len(runner_error), 1)
        self.assertTrue((self.root / "stopped-long").exists())
        self.assertEqual(self._stamps("end", "long"), [])

    def test_a_marker_a_killed_probe_left_in_an_earlier_round_does_not_hold_onion_runs(
        self,
    ):
        self.tor_lock.with_name(self.tor_lock.name + ".recreate-pending").touch()
        self._job(0, "onion", 0.1, tor=True)
        (self.jobs / rp.SEALED).touch()
        with patch.object(rp.signal, "signal"):
            code = rp.main(
                [
                    str(self.jobs),
                    "2",
                    "0.05",
                    "36",
                    "0.5",
                    "0",
                    str(self.tor_lock),
                    "3",
                ]
            )
        self.assertEqual(code, 0)
        self.assertEqual(self._result("onion")["rc"], 0)

    def test_an_onion_job_waits_while_tor_is_being_recreated(self):
        self._job(0, "onion", 0.1, tor=True)
        self._job(1, "clear", 0.1)
        writer = os.open(self.tor_lock, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(writer, fcntl.LOCK_EX)
        (self.jobs / rp.SEALED).touch()
        runner = threading.Thread(target=self._run, args=(2,))
        runner.start()
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and not (
                self.trace.exists() and self._stamps("end", "clear")
            ):
                time.sleep(0.05)
            self.assertEqual(len(self._stamps("end", "clear")), 1)
            self.assertEqual(self._stamps("start", "onion"), [])
            released = time.time()
        finally:
            fcntl.flock(writer, fcntl.LOCK_UN)
            os.close(writer)
            runner.join(timeout=10)
        self.assertGreaterEqual(self._stamps("start", "onion")[0], released)

    def test_onion_jobs_share_tor_with_each_other(self):
        self._job(0, "onion-a", 0.1, tor=True, timeout=10, until="onion-b")
        self._job(1, "onion-b", 0.1, tor=True, timeout=10, until="onion-a")
        (self.jobs / rp.SEALED).touch()
        self.assertEqual(self._run(2), 0)
        self.assertFalse(self._result("onion-a")["timed_out"])
        self.assertFalse(self._result("onion-b")["timed_out"])
        self.assertEqual(self._peak(), 2)

    def test_onion_jobs_stay_within_the_tor_cap(self):
        for index, name in enumerate(["onion-a", "onion-b", "onion-c"]):
            self._job(
                index,
                name,
                0.4,
                tor=True,
                timeout=10,
                until="clear",
            )
        self._job(3, "clear", 0.4)
        (self.jobs / rp.SEALED).touch()
        self.assertEqual(self._run(4, onion_cap=1), 0)
        onion = sorted(
            (self._stamps("start", name)[0], self._stamps("end", name)[0])
            for name in ("onion-a", "onion-b", "onion-c")
        )
        for (_, previous_end), (next_start, _) in itertools.pairwise(onion):
            self.assertGreaterEqual(next_start, previous_end)
        self.assertLess(self._stamps("start", "clear")[0], onion[0][1])

    def test_a_dropped_identity_provider_runs_none_of_its_dependents_here(self):
        head = "web-app-keycloak"
        self._job(1, "a", 0.1, after=[head])
        self._job(2, "b", 0.1, after=[head])
        self._job(3, "c", 0.1, after=[head, "b"])
        (self.jobs / rp.SEALED).touch()
        self.assertEqual(self._run(3), 0)
        self.assertFalse(self.trace.exists())
        self.assertEqual(self._result("a")["deferred"], [head])
        self.assertEqual(self._result("c")["deferred"], [head, "b"])
        self.assertNotIn("rc", self._result("b"))

    def test_no_onion_job_starts_while_a_recreate_is_pending(self):
        self._job(0, "onion", 0.1, tor=True)
        pending = self.tor_lock.with_name(self.tor_lock.name + ".recreate-pending")
        pending.touch()
        (self.jobs / rp.SEALED).touch()
        runner = threading.Thread(target=self._run, args=(2,))
        runner.start()
        time.sleep(0.5)
        self.assertFalse(self.trace.exists())
        cleared = time.time()
        pending.unlink()
        runner.join(timeout=10)
        self.assertGreaterEqual(self._stamps("start", "onion")[0], cleared)


if __name__ == "__main__":
    unittest.main()
