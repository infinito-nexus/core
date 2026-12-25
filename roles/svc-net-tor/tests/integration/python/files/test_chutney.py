from __future__ import annotations

import importlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

unit = importlib.import_module(
    "roles.svc-net-tor.tests.unit.python.test_chutney_cluster_net"
)
CHUTNEY = unit.CHUTNEY
LOOPBACK = unit.LOOPBACK
_evaluate = unit._evaluate

SCRIPT = PROJECT_ROOT / "roles/svc-net-tor/files/shell/chutney.sh"
UPSTREAM_BASES = {
    "orport": 5100,
    "dirport": 7100,
    "controlport": 8000,
    "socksport": 9000,
    "extorport": 9500,
    "ptport": 9900,
    "dnsport": 10000,
}
ADDRESS = "10.0.0.1"
FAKE_CHUTNEY = """#!/usr/bin/env python3
import json
import os
import pathlib
import sys

root = pathlib.Path.cwd()
spec = json.loads((root / "fake.json").read_text())
with (root / "calls.jsonl").open("a") as log:
    env = [os.environ.get(f"CHUTNEY_{name}") for name in ("LISTEN_ADDRESS", "LAUNCH_PHASE")]
    log.write(json.dumps([sys.argv[1:], *env]) + "\\n")
if sys.argv[1] == "init":
    (root / "net").mkdir()
    (root / "net/address").write_text(os.environ["CHUTNEY_LISTEN_ADDRESS"])
if sys.argv[1] == "configure":
    address = (root / "net/address").read_text()
    authorities = [
        f"DirAuthority test{n:03d}a orport={5100 + n} {address}:{7100 + n} FP{n}"
        for n in range(spec["authorities"])
    ]
    for n in range(spec["nodes"]):
        node = root / "net/nodes" / f"{n:03d}a"
        node.mkdir(parents=True)
        lines = ["TestingTorNetwork 1", f"DataDirectory {node}", *authorities]
        (node / "torrc").write_text("\\n".join(lines) + "\\n")
if sys.argv[1] == "start":
    running = []
    for pidfile in sorted((root / "net/nodes").glob("*/pid")):
        try:
            os.kill(int(pidfile.read_text()), 0)
        except OSError:
            continue
        running.append(pidfile.parent.name)
    (root / "running.json").write_text(json.dumps(running))
if sys.argv[1] == spec.get("failing"):
    sys.exit(1)
"""


def _tornet(bases: dict[str, int]) -> str:
    lines = [f"        self.{name}_base: int = {port}" for name, port in bases.items()]
    return "class Network:\n    def __init__(self) -> None:\n" + "\n".join(lines) + "\n"


def _checkout(root: Path, nodes: int, authorities: int, bases: dict[str, int]) -> Path:
    checkout = root / "chutney"
    (checkout / "lib/chutney").mkdir(parents=True)
    (checkout / "lib/chutney/TorNet.py").write_text(_tornet(bases))
    (checkout / "chutney").write_text(FAKE_CHUTNEY)
    (checkout / "chutney").chmod(0o755)
    (checkout / "fake.json").write_text(
        json.dumps({"nodes": nodes, "authorities": authorities})
    )
    return checkout


def _scratch(path: Path) -> str:
    return path.read_text()  # nocheck: cache-read tempdir checkout


def _calls(checkout: Path) -> list[list]:
    lines = _scratch(checkout / "calls.jsonl").splitlines()
    return [json.loads(line) for line in lines]


def _script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", str(SCRIPT), *args], capture_output=True, text=True, check=False
    )


def _build(checkout: Path, address: str) -> subprocess.CompletedProcess[str]:
    return _script(
        "build",
        str(checkout),
        CHUTNEY["net"],
        address,
        _evaluate("TOR_CHUTNEY_PORT_BASES"),
        str(CHUTNEY["port_span"]),
    )


class TestChutneyClusterNet(unittest.TestCase):
    def test_the_build_moves_every_declared_base_and_bakes_the_net(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            checkout = _checkout(
                Path(root), nodes=9, authorities=4, bases=UPSTREAM_BASES
            )
            built = _build(checkout, address=ADDRESS)
            self.assertEqual(built.returncode, 0, built.stderr)
            tornet = _scratch(checkout / "lib/chutney/TorNet.py")
            self.assertEqual(
                tornet, _tornet({**UPSTREAM_BASES, **CHUTNEY["port_bases"]})
            )
            (init, configure) = _calls(checkout)
            self.assertEqual(init, [["init", "--net", CHUTNEY["net"]], ADDRESS, None])
            self.assertEqual(configure[0], ["configure"])
            torrcs = sorted((checkout / "net/nodes").glob("*/torrc"))
            self.assertEqual(len(torrcs), 9)
            for torrc in torrcs:
                self.assertTrue(_scratch(torrc).endswith("NumCPUs 1\n"))
            conf = _scratch(checkout / "chutney-net.conf").splitlines()
            self.assertEqual(conf, sorted(set(conf)))
            self.assertEqual(conf[4:], ["TestingTorNetwork 1"])
            for line in conf[:4]:
                self.assertRegex(line, r"^DirAuthority \S+ orport=\d+ 10\.0\.0\.1:\d+ ")

    def test_the_build_refuses_what_would_leak_or_collide(self) -> None:
        cases = {
            "a base chutney no longer sets": {
                "nodes": 9,
                "authorities": 4,
                "bases": {k: v for k, v in UPSTREAM_BASES.items() if k != "dnsport"},
            },
            "more nodes than one base hands out": {
                "nodes": CHUTNEY["port_span"] + 1,
                "authorities": 4,
                "bases": UPSTREAM_BASES,
            },
            "no authority, so the public network": {
                "nodes": 9,
                "authorities": 0,
                "bases": UPSTREAM_BASES,
            },
        }
        for case, spec in cases.items():
            with self.subTest(case=case), tempfile.TemporaryDirectory() as root:
                built = _build(_checkout(Path(root), **spec), address=ADDRESS)
                self.assertNotEqual(built.returncode, 0)
                self.assertIn("[tor-chutney] ERROR:", built.stderr)

    def test_only_the_node_holding_the_address_starts_the_net(self) -> None:
        for address, starts in ((LOOPBACK, True), ("192.0.2.1", False)):
            with self.subTest(address=address), tempfile.TemporaryDirectory() as root:
                checkout = _checkout(
                    Path(root), nodes=9, authorities=4, bases=UPSTREAM_BASES
                )
                self.assertEqual(_build(checkout, address).returncode, 0)
                conf = Path(root) / "run/tor/chutney-net.conf"
                ran = _script("run", str(checkout), address, str(conf))
                self.assertEqual(ran.returncode, 0, ran.stderr)
                self.assertEqual(
                    _scratch(conf), _scratch(checkout / "chutney-net.conf")
                )
                started = [(*call[0], call[2]) for call in _calls(checkout)[2:]]
                every_relay = [
                    (step, phase)
                    for phase in ("1", "2")
                    for step in ("start", "wait_for_bootstrap")
                ]
                self.assertEqual(started, every_relay if starts else [])

    def test_a_restarted_owner_starts_every_node_again(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            checkout = _checkout(
                Path(root), nodes=9, authorities=4, bases=UPSTREAM_BASES
            )
            self.assertEqual(_build(checkout, LOOPBACK).returncode, 0)
            for node in (checkout / "net/nodes").iterdir():
                (node / "pid").write_text(str(os.getpid()))
            conf = Path(root) / "run/tor/chutney-net.conf"
            ran = _script("run", str(checkout), LOOPBACK, str(conf))
            self.assertEqual(ran.returncode, 0, ran.stderr)
            running = json.loads(_scratch(checkout / "running.json"))
            self.assertEqual(running, [])

    def test_an_owner_whose_net_does_not_come_up_fails(self) -> None:
        for failing in ("start", "wait_for_bootstrap"):
            with self.subTest(failing=failing), tempfile.TemporaryDirectory() as root:
                checkout = _checkout(
                    Path(root), nodes=9, authorities=4, bases=UPSTREAM_BASES
                )
                self.assertEqual(_build(checkout, LOOPBACK).returncode, 0)
                (checkout / "fake.json").write_text(json.dumps({"failing": failing}))
                conf = Path(root) / "run/tor/chutney-net.conf"
                ran = _script("run", str(checkout), LOOPBACK, str(conf))
                self.assertNotEqual(ran.returncode, 0)

    def test_a_node_without_the_baked_net_does_not_start_tor(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            checkout = _checkout(
                Path(root), nodes=9, authorities=4, bases=UPSTREAM_BASES
            )
            conf = Path(root) / "run/tor/chutney-net.conf"
            ran = _script("run", str(checkout), LOOPBACK, str(conf))
            self.assertNotEqual(ran.returncode, 0)
            self.assertFalse(conf.exists())
            self.assertFalse((checkout / "calls.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
