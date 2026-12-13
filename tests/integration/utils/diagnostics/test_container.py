from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.paths import read_group_path

_unit = importlib.import_module("tests.unit.python.utils.diagnostics.test_container")

DOMAIN = _unit.DOMAIN
_cp = _unit._cp
_load = _unit._load
_ENV = mock.patch.dict(
    os.environ,
    {"INFINITO_DNS53_SAMPLER_LOG": read_group_path("FILE_DNS53_SAMPLER_LOG")},
)


def setUpModule():
    _ENV.start()


def tearDownModule():
    _ENV.stop()


class InZoneProbeTests(unittest.TestCase):
    """The probe is a shell one-liner, so run it: svc-net-tor keeps the onion
    zone in a drop-in and leaves only a conf-dir pointer in the main file."""

    def _zone(self, main: Path) -> str:
        probe = _load().host._INZONE_PROBE.replace("/etc/dnsmasq.conf", str(main))
        inner = probe.split("rescue-probe.$(", 1)[1].rsplit(")", 1)[0]
        proc = subprocess.run(
            ["sh", "-c", inner], capture_output=True, text=True, check=False
        )
        return proc.stdout.strip()

    def test_a_zone_in_a_drop_in_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            drop_ins = Path(tmp) / "dnsmasq.d"
            drop_ins.mkdir()
            (drop_ins / "tor-onion.conf").write_text(
                "address=/abc123.onion/127.0.0.1\n", encoding="utf-8"
            )
            main = Path(tmp) / "dnsmasq.conf"
            main.write_text(f"conf-dir={drop_ins},*.conf\n", encoding="utf-8")
            self.assertEqual(self._zone(main), "abc123.onion")

    def test_a_zone_in_the_main_file_still_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            main = Path(tmp) / "dnsmasq.conf"
            main.write_text(f"address=/{DOMAIN}/192.0.2.1\n", encoding="utf-8")
            self.assertEqual(self._zone(main), DOMAIN)

    def test_a_config_without_a_zone_yields_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            main = Path(tmp) / "dnsmasq.conf"
            main.write_text("no-resolv\nserver=192.0.2.1\n", encoding="utf-8")
            self.assertEqual(self._zone(main), "")


class CollectTests(unittest.TestCase):
    def test_root_keys_are_recorded_by_fingerprint_never_by_key(self):
        if not shutil.which("ssh-keygen"):
            self.fail("ssh-keygen is required to fingerprint a real key")
        mod = _load()
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "snapshot"
            key = Path(td) / "id_ed25519"
            subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-t",
                    "ed25519",
                    "-N",
                    "",
                    "-C",
                    "probe",
                    "-f",
                    str(key),
                ],
                check=True,
            )
            public = key.with_suffix(
                ".pub"
            ).read_text(  # nocheck: cache-read - tempdir fixture
                encoding="utf-8"
            )
            authorized = Path(td) / "authorized_keys"
            authorized.write_text(public, encoding="utf-8")
            fingerprint = subprocess.run(
                ["ssh-keygen", "-l", "-f", str(authorized)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.split()[1]
            real_run = mod.best_effort.run
            with mock.patch.object(
                mod.best_effort,
                "run",
                side_effect=lambda cmd, **kw: (
                    _cp(cmd) if cmd[0] == "sshd" else real_run(cmd, **kw)
                ),
            ):
                mod.host.collect_ssh_login(out, str(authorized))
            recorded = (
                out / "root-authorized-keys.txt"
            ).read_text(  # nocheck: cache-read - tempdir fixture
                encoding="utf-8"
            )
            mod.best_effort.capture(out, "copied.txt", ["cat", str(authorized)])
            copied = (
                out / "copied.txt"
            ).read_text(  # nocheck: cache-read - tempdir fixture
                encoding="utf-8"
            )
        self.assertIn(fingerprint, recorded)
        self.assertNotIn(public.split()[1], recorded)
        with self.subTest("negative control: a plain copy of the file leaks the key"):
            self.assertIn(public.split()[1], copied)


class RecurseTests(unittest.TestCase):
    def test_the_shipped_modules_run_without_the_repository(self):
        mod = _load()
        shipped: dict[str, bytes] = {}

        def fake_run(cmd, **kw):
            if cmd[-1] == "{{.Names}}":
                return _cp(cmd, stdout=b"node1\n")
            if "{{.Id}}" in cmd:
                return _cp(cmd, stdout=b"d00d1234\n")
            if "cat >" in " ".join(cmd):
                shipped[cmd[-1].rsplit("/", 1)[1]] = kw["stdin"]
            return _cp(cmd)

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(mod.best_effort, "run", side_effect=fake_run):
                mod.recurse(Path(td), "docker", "app", "", 0, [], "S")
            staged = Path(td) / "staged"
            staged.mkdir()
            for name, body in shipped.items():
                (staged / name).write_bytes(body)
            env = {
                **os.environ,
                "INFINITO_RESCUE_DIAGNOSTICS_DIR": str(Path(td) / "out"),
                mod.best_effort.DEADLINE_ENV: str(time.time() - 1),
                mod._LOCAL_DUMPS_ENV: "",
            }
            proc = subprocess.run(
                [sys.executable, "-I", str(staged / "container.py"), "app"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            snapshots = list((Path(td) / "out").glob("app-*/meta.txt"))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(len(snapshots), 1, proc.stderr)


class HelperTests(unittest.TestCase):
    def test_run_never_raises_on_missing_binary(self):
        mod = _load()
        result = mod.best_effort.run(["/does/not/exist-xyz"])
        self.assertEqual(result.returncode, 124)


class DeadlineTests(unittest.TestCase):
    def test_a_running_command_is_cut_at_the_deadline(self):
        mod = _load()
        with mock.patch.dict(
            os.environ, {mod.best_effort.DEADLINE_ENV: str(time.time() + 1)}
        ):
            started = time.monotonic()
            result = mod.best_effort.run(["sleep", "30"])
        self.assertEqual(result.returncode, 124)
        self.assertLess(time.monotonic() - started, 10)


if __name__ == "__main__":
    unittest.main()
