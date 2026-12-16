from __future__ import annotations

import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import dataclass
from pathlib import Path

from cli.administration.deploy.development.deploy.required import main
from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "scripts" / "system" / "kernel" / "devices" / "load.sh"
KVM = "/dev/kvm"
VSOCK = "/dev/vhost-vsock"
NODE_CHECK = 'if [ ! -c "${DEV_ROOT%/}${device}" ]; then'
MODPROBE_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >>"${STUB_LOG}"
if [ -n "${STUB_FAIL}" ]; then
\techo "modprobe: FATAL: Module $1 not found" >&2
\texit 1
fi
if [ -n "${STUB_NODE}" ]; then
\tmkdir -p "${STUB_ROOT}/dev"
\tln -sf /dev/null "${STUB_ROOT}${STUB_NODE}"
fi
"""


@dataclass
class _Run:
    done: subprocess.CompletedProcess
    loaded: list[str]


def _incus_devices() -> list[str]:
    """
    Returns:
        What the device printer prints for svc-virt-incus.
    """
    out = io.StringIO()
    with redirect_stdout(out):
        main([str(PROJECT_ROOT / "roles"), "svc-virt-incus"])
    return out.getvalue().splitlines()


def _run(
    devices: list[str],
    *,
    node: str,
    script: Path,
    fail: bool = False,
) -> _Run:
    """Args:
        devices: the device paths handed to the loader.
        node: the device node a successful modprobe creates, "" for none.
        fail: whether modprobe fails.
        script: the loader, the real one or a planted copy.

    Returns:
        The finished loader and every module the modprobe stub was asked for.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        stub = bin_dir / "modprobe"
        stub.write_text(MODPROBE_STUB)
        stub.chmod(0o755)
        dev_root = root / "host"
        dev_root.mkdir()
        log = root / "modprobe.log"
        log.touch()
        env = {k: v for k, v in os.environ.items() if k != "BASH_ENV"}
        env.update(
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            STUB_LOG=str(log),
            STUB_ROOT=str(dev_root),
            STUB_NODE=node,
            STUB_FAIL="1" if fail else "",
        )
        done = subprocess.run(
            ["bash", str(script), str(dev_root), *devices],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        loaded = log.read_text().splitlines()  # nocheck: cache-read  stub call log
        return _Run(done, loaded)


class TestLoadDevices(unittest.TestCase):
    def test_incus_gets_vhost_vsock_before_its_stack_starts(self) -> None:
        run = _run(_incus_devices(), node=VSOCK, script=SCRIPT)
        self.assertEqual(run.done.returncode, 0, run.done.stderr)
        self.assertEqual(run.loaded, ["vhost_vsock"])
        self.assertIn(f"{VSOCK}: vhost_vsock loaded", run.done.stdout)
        self.assertIn(f"{KVM}: no kernel module provides it", run.done.stdout)

    def test_a_failed_modprobe_fails_the_job(self) -> None:
        run = _run([VSOCK], node=VSOCK, script=SCRIPT, fail=True)
        self.assertEqual(run.done.returncode, 1)
        self.assertIn("modprobe vhost_vsock failed", run.done.stderr)
        self.assertIn("Module vhost_vsock not found", run.done.stderr)

    def test_a_node_absent_after_modprobe_fails_the_job(self) -> None:
        run = _run([VSOCK], node="", script=SCRIPT)
        self.assertEqual(run.done.returncode, 1)
        self.assertIn(f"{VSOCK} is no character device", run.done.stderr)

    def test_a_device_no_module_provides_loads_nothing(self) -> None:
        run = _run([KVM], node=VSOCK, script=SCRIPT)
        self.assertEqual(run.done.returncode, 0, run.done.stderr)
        self.assertEqual(run.loaded, [])

    def test_no_device_fails_the_job(self) -> None:
        run = _run([], node=VSOCK, script=SCRIPT)
        self.assertEqual(run.done.returncode, 1)
        self.assertIn("name at least one device path", run.done.stderr)

    def test_negative_control_a_loader_without_the_node_check_passes_a_missing_node(
        self,
    ) -> None:
        source = read_text(str(SCRIPT))
        self.assertEqual(source.count(NODE_CHECK), 1)
        with tempfile.TemporaryDirectory() as tmp:
            planted = Path(tmp) / "load.sh"
            planted.write_text(source.replace(NODE_CHECK, "if false; then"))
            run = _run([VSOCK], node="", script=planted)
        self.assertEqual(run.done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
