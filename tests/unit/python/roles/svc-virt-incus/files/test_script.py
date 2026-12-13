from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-virt-incus"
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})

_SPEC = importlib.util.spec_from_file_location(
    "incus_restore_helper", ROLE / "files" / "python" / "script.py"
)
HELPER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(HELPER)

MARKER = VARS["INCUS_SNAPSHOT_MARKER"]
CERT = VARS["INCUS_SNAPSHOT_CERT_PREFIX"]
PROJECT = VARS["INCUS_INSTANCE_PROJECT_PREFIX"]
REQUEST = VARS["INCUS_SNAPSHOT_RESTORE_PREFIX"]
DISK_ONLY = VARS["INCUS_SNAPSHOT_DISK_ONLY"]
KEEP = ["pi=10"]
PROTECT = ["pi=3"]
BRIDGE = "instbr0"
UPLINK = "eth0"
DECLARED = {
    "config": {"limits.cpu": "2", "boot.autostart": "false"},
    "devices": {"root": {"type": "disk", "path": "/", "pool": "default"}},
    "profiles": [],
    "description": "declared",
}
PLANTED = {
    "config": {
        "limits.cpu": "2",
        "boot.autostart": "true",
        "security.privileged": "true",
    },
    "devices": {
        **DECLARED["devices"],
        "usb9": {"type": "usb", "vendorid": "046d", "productid": "0825"},
        "host": {"type": "disk", "source": "/srv/revoked", "path": "/mnt"},
    },
    "profiles": ["default"],
    "description": "planted",
}


def _certificate(name: str, **overrides) -> dict:
    entry = {
        "name": f"{CERT}{name}",
        "description": MARKER,
        "restricted": True,
        "projects": [f"{PROJECT}{name}"],
        "fingerprint": name,
    }
    entry.update(overrides)
    return entry


def _snapshot(name: str, created: str = "2026-12-03T00:00:00Z", **state) -> dict:
    return {"name": name, "created_at": created, **(state or copy.deepcopy(DECLARED))}


class FakeHost:
    """Args:
    certificates: the trust store.
    instances: ``{name: {"state": instance, "snapshots": [snapshot, ...]}}``.
    docker: whether the DOCKER-USER chain exists.
    disk_only: whether the server knows disk-only restore; one that does not
        ignores the request field and restores everything.
    """

    def __init__(
        self,
        certificates: list,
        instances: dict,
        docker: bool = True,
        disk_only: bool = True,
    ):
        self.certificates = certificates
        self.instances = instances
        self.docker = docker
        self.extensions = [DISK_ONLY] if disk_only else []
        self.rules: list[list[str]] = []
        self.calls: list[list[str]] = []
        self.running: list[set[str]] = []

    def _observe(self, instance: dict) -> None:
        if instance["state"]["status"] == "Running":
            self.running.append(set(instance["state"]["devices"]))

    def _done(self, stdout: object = "", code: int = 0, check: bool = True):
        if code and check:
            raise subprocess.CalledProcessError(code, "fake", stderr="refused")
        text = stdout if isinstance(stdout, str) else json.dumps(stdout)
        return SimpleNamespace(stdout=text, returncode=code)

    def _iptables(self, args: list[str], check: bool):
        if args[1] == "-n":
            return self._done(code=0 if self.docker else 1, check=check)
        rule = args[3:]
        if args[1] == "-C":
            return self._done(code=0 if rule in self.rules else 1, check=check)
        if args[1] == "-D":
            self.rules.remove(rule)
        else:
            self.rules.insert(0, rule)
        return self._done()

    def _query(self, args: list[str]):
        path = args[-1]
        if path == "/1.0":
            return self._done({"api_extensions": self.extensions})
        if path.startswith("/1.0/certificates"):
            return self._done(self.certificates)
        instance = self.instances[path.split("/")[3].split("?")[0]]
        if "/snapshots" in path:
            return self._done(instance["snapshots"])
        return self._done(instance["state"])

    def _restore(self, instance: dict, snapshot: dict, args: list[str]) -> None:
        state = instance["state"]
        if not ("--diskonly" in args and self.extensions):
            state.update({k: copy.deepcopy(snapshot[k]) for k in DECLARED})
        state["restored"] = snapshot["name"]

    def run(self, args, check=False, **_kwargs):
        self.calls.append(list(args))
        if args[0] == "iptables":
            return self._iptables(list(args), check)
        if args[1] == "query":
            return self._query(list(args))
        verb, name = args[1], args[3] if args[1] == "snapshot" else args[-3]
        instance = self.instances[name]
        if verb == "snapshot":
            snapshot = next(
                (s for s in instance["snapshots"] if s["name"] == args[4]), None
            )
            if snapshot is None:
                return self._done(code=1, check=check)
            if args[2] == "delete":
                instance["snapshots"].remove(snapshot)
            else:
                self._restore(instance, snapshot, list(args))
        elif verb == "stop":
            instance["state"]["status"] = "Stopped"
        elif verb == "start":
            instance["state"]["status"] = "Running"
        self._observe(instance)
        return self._done()

    def reboot(self) -> None:
        for instance in self.instances.values():
            autostart = instance["state"]["config"].get("boot.autostart") == "true"
            instance["state"]["status"] = "Running" if autostart else "Stopped"
            self._observe(instance)


def _main(
    host: FakeHost, opted: bool = True, retire: bool = False, paused: bool = False
) -> int:
    argv = ["script.py", "--bridge", BRIDGE, "--uplink", UPLINK]
    if retire:
        argv.append("--retire")
    with tempfile.TemporaryDirectory() as scratch:
        pause = Path(scratch) / "pause"
        if paused:
            pause.touch()
        if opted:
            argv += [
                "--marker",
                MARKER,
                "--certificate-prefix",
                CERT,
                "--project-prefix",
                PROJECT,
                "--request-prefix",
                REQUEST,
                "--disk-only-extension",
                DISK_ONLY,
                "--pause-file",
                str(pause),
                "--keep",
                *KEEP,
                "--protect",
                *PROTECT,
            ]
        return _run_main(host, argv)


def _run_main(host: FakeHost, argv: list[str]) -> int:
    with (
        unittest.mock.patch.object(HELPER.subprocess, "run", side_effect=host.run),
        unittest.mock.patch.object(HELPER.sys, "argv", argv),
        unittest.mock.patch("builtins.print"),
    ):
        return HELPER.main()


def _pi(snapshots: list, status: str = "Running") -> dict:
    return {
        "pi": {
            "state": {**copy.deepcopy(DECLARED), "status": status},
            "snapshots": snapshots,
        }
    }


def _planted_host(status: str = "Running", disk_only: bool = True) -> FakeHost:
    snapshots = [
        _snapshot("snap0", **copy.deepcopy(PLANTED)),
        _snapshot(f"{REQUEST}snap0"),
    ]
    return FakeHost([_certificate("pi")], _pi(snapshots, status), disk_only=disk_only)


def _check_restore(case: unittest.TestCase, status: str = "Running") -> None:
    host = _planted_host(status)
    case.assertEqual(_main(host), 0)
    state = host.instances["pi"]["state"]
    case.assertEqual(state["restored"], "snap0")
    case.assertEqual(state["status"], status)
    case.assertEqual({key: state[key] for key in DECLARED}, DECLARED)
    case.assertEqual([s["name"] for s in host.instances["pi"]["snapshots"]], ["snap0"])
    host.reboot()
    for devices in host.running:
        case.assertLessEqual(devices, set(DECLARED["devices"]))


def _full_restore(original):
    def call(*args: str) -> str:
        return original(*(arg for arg in args if arg != "--diskonly"))

    return call


def _check_paused(case: unittest.TestCase) -> None:
    host = _planted_host()
    case.assertEqual(_main(host, paused=True), 0)
    case.assertNotIn("restored", host.instances["pi"]["state"])
    case.assertEqual(len(host.instances["pi"]["snapshots"]), 2)


def _check_old_server(case: unittest.TestCase) -> None:
    host = _planted_host(disk_only=False)
    case.assertEqual(_main(host), 1)
    state = host.instances["pi"]["state"]
    case.assertNotIn("restored", state)
    case.assertEqual(state["devices"], DECLARED["devices"])


def _unguarded(snapshots: list, prefix: str) -> tuple[list[str], str | None]:
    names = {snapshot["name"] for snapshot in snapshots}
    requests = sorted(
        (s for s in snapshots if s["name"].startswith(prefix)),
        key=lambda snapshot: snapshot["created_at"],
    )
    target = None
    for request in requests:
        wanted = request["name"][len(prefix) :]
        if HELPER.SNAPSHOT_NAME.fullmatch(wanted) and wanted in names:
            target = wanted
    return [request["name"] for request in requests], target


def _check_nested_request(case: unittest.TestCase) -> None:
    snapshots = [
        _snapshot("snap0"),
        _snapshot(f"{REQUEST}snap0", "2026-12-03T01:00:00Z"),
        _snapshot(f"{REQUEST}{REQUEST}snap0", "2026-12-03T02:00:00Z"),
    ]
    host = FakeHost([_certificate("pi")], _pi(snapshots))
    _main(host)
    case.assertEqual(host.instances["pi"]["state"].get("restored"), "snap0")


def _accepted(rules: list[list[str]], iif: str, oif: str, state: str) -> bool:
    for rule in rules:
        fields = dict(zip(rule[::2], rule[1::2], strict=False))
        states = fields.get("--ctstate", state.upper()).split(",")
        if (
            fields.get("-i") == iif
            and fields.get("-o") == oif
            and state.upper() in states
        ):
            return True
    return False


def _check_egress(case: unittest.TestCase) -> None:
    host = FakeHost([], {})
    _main(host, opted=False)
    _main(host, opted=False)
    for iif, oif, state, accepted in (
        (BRIDGE, UPLINK, "new", True),
        (UPLINK, BRIDGE, "established", True),
        (UPLINK, BRIDGE, "new", False),
        (BRIDGE, "docker0", "new", False),
        ("docker0", BRIDGE, "new", False),
    ):
        case.assertEqual(
            _accepted(host.rules, iif, oif, state), accepted, (iif, oif, state)
        )
    case.assertEqual(len(host.rules), 2)


class TestEgress(unittest.TestCase):
    def test_the_bridge_reaches_only_the_uplink_and_its_replies(self):
        _check_egress(self)

    def test_an_unconditional_return_rule_fails_the_check(self):
        def broken(bridge, uplink):
            return [
                ["-i", bridge, "-o", uplink, "-j", "ACCEPT"],
                ["-i", uplink, "-o", bridge, "-j", "ACCEPT"],
            ]

        with (
            unittest.mock.patch.object(HELPER, "egress_rules", broken),
            self.assertRaises(AssertionError),
        ):
            _check_egress(self)

    def test_a_host_without_docker_gets_no_rule(self):
        host = FakeHost([], {}, docker=False)
        self.assertEqual(_main(host, opted=False), 0)
        self.assertEqual(host.rules, [])

    def test_retiring_removes_the_rules(self):
        host = FakeHost([], {})
        _main(host, opted=False)
        _main(host, opted=False)
        self.assertEqual(_main(host, opted=False, retire=True), 0)
        self.assertEqual(host.rules, [])

    def test_without_opt_in_no_instance_is_read(self):
        host = FakeHost([_certificate("pi")], _pi([_snapshot(f"{REQUEST}x")]))
        _main(host, opted=False)
        self.assertEqual([c for c in host.calls if c[0] == "incus"], [])


class TestOwnedInstances(unittest.TestCase):
    def test_only_trust_entries_the_role_created_are_served(self):
        certificates = [
            _certificate("pi"),
            _certificate("op", description="added by the operator"),
            _certificate("wide", projects=[f"{PROJECT}wide", "default"]),
            _certificate("open", restricted=False),
            {"name": "ws-x", "description": MARKER, "restricted": True},
        ]
        self.assertEqual(
            HELPER.owned_instances(certificates, MARKER, CERT, PROJECT),
            {"pi": f"{PROJECT}pi"},
        )


class TestRestore(unittest.TestCase):
    def test_a_restore_keeps_the_declared_state_and_autostart(self):
        _check_restore(self)

    def test_a_full_restore_fails_the_check(self):
        with (
            unittest.mock.patch.object(HELPER, "_incus", _full_restore(HELPER._incus)),
            self.assertRaises(AssertionError),
        ):
            _check_restore(self)

    def test_a_stopped_instance_stays_stopped(self):
        _check_restore(self, "Stopped")

    def test_a_helper_that_always_starts_fails_the_check(self):
        serve = HELPER._serve

        def serve_and_start(
            instance: str, project: str, prefix: str, keep: int, protect: int
        ) -> None:
            serve(instance, project, prefix, keep, protect)
            HELPER._incus("start", instance, "--project", project)

        with (
            unittest.mock.patch.object(HELPER, "_serve", serve_and_start),
            self.assertRaises(AssertionError),
        ):
            _check_restore(self, "Stopped")

    def test_a_held_pause_file_serves_nothing(self):
        _check_paused(self)

    def test_a_helper_blind_to_the_pause_file_fails_the_check(self):
        with (
            unittest.mock.patch.object(HELPER.Path, "exists", lambda _path: False),
            self.assertRaises(AssertionError),
        ):
            _check_paused(self)

    def test_a_server_without_disk_only_restore_serves_nothing(self):
        _check_old_server(self)

    def test_serving_on_a_server_without_disk_only_restore_fails_the_check(self):
        with (
            unittest.mock.patch.object(HELPER, "disk_only", lambda _server, _ext: True),
            self.assertRaises(AssertionError),
        ):
            _check_old_server(self)

    def test_a_request_for_a_request_restores_the_real_snapshot(self):
        _check_nested_request(self)

    def test_a_plan_that_accepts_a_request_as_target_fails_the_check(self):
        with (
            unittest.mock.patch.object(HELPER, "restore_plan", _unguarded),
            self.assertRaises(AssertionError),
        ):
            _check_nested_request(self)

    def test_requests_without_a_real_target_restore_nothing(self):
        snapshots = [
            _snapshot("snap0"),
            _snapshot(f"{REQUEST}missing"),
            _snapshot(f"{REQUEST}../snap0"),
        ]
        requests, target = HELPER.restore_plan(snapshots, REQUEST)
        self.assertIsNone(target)
        self.assertEqual(len(requests), 2)

    def test_the_newest_request_wins(self):
        snapshots = [
            _snapshot("old"),
            _snapshot("new"),
            _snapshot(f"{REQUEST}new", "2026-12-03T02:00:00Z"),
            _snapshot(f"{REQUEST}old", "2026-12-03T01:00:00Z"),
        ]
        self.assertEqual(HELPER.restore_plan(snapshots, REQUEST)[1], "new")

    def test_an_instance_without_a_role_trust_entry_is_never_touched(self):
        host = FakeHost(
            [_certificate("pi", description="added by the operator")],
            _pi([_snapshot("snap0"), _snapshot(f"{REQUEST}snap0")]),
        )
        _main(host)
        self.assertNotIn("restored", host.instances["pi"]["state"])
        self.assertEqual(len(host.instances["pi"]["snapshots"]), 2)


def _crowded_host() -> FakeHost:
    snapshots = [
        _snapshot(f"snap{index:02d}", f"2026-12-03T00:{index:02d}:00Z")
        for index in range(15)
    ]
    return FakeHost([_certificate("pi")], _pi(snapshots))


def _check_prune(case: unittest.TestCase) -> None:
    host = _crowded_host()
    case.assertEqual(_main(host), 0)
    case.assertEqual(
        [f"snap{index:02d}" for index in [0, 1, 2, *range(5, 15)]],
        [snapshot["name"] for snapshot in host.instances["pi"]["snapshots"]],
    )


class TestPrune(unittest.TestCase):
    def test_only_the_oldest_and_the_newest_snapshots_stay(self):
        _check_prune(self)

    def test_a_flood_never_pushes_out_the_protected_baselines(self):
        snapshots = [
            _snapshot(f"snap{index:02d}", f"2026-12-03T00:{index:02d}:00Z")
            for index in range(40)
        ]
        pruned = HELPER.prune_plan(snapshots, REQUEST, 10, 3)
        self.assertEqual([f"snap{index:02d}" for index in range(3, 30)], pruned)

    def test_a_helper_that_ignores_the_protected_count_fails_the_check(self):
        prune = HELPER.prune_plan
        with (
            unittest.mock.patch.object(
                HELPER,
                "prune_plan",
                lambda snapshots, prefix, keep, _protect: prune(
                    snapshots, prefix, keep, 0
                ),
            ),
            self.assertRaises(AssertionError),
        ):
            _check_prune(self)

    def test_a_helper_that_never_prunes_fails_the_check(self):
        with (
            unittest.mock.patch.object(HELPER, "prune_plan", return_value=[]),
            self.assertRaises(AssertionError),
        ):
            _check_prune(self)

    def test_a_restore_request_is_not_counted_as_a_snapshot(self):
        snapshots = [_snapshot("snap0"), _snapshot(f"{REQUEST}snap0")]
        self.assertEqual([], HELPER.prune_plan(snapshots, REQUEST, 1, 0))

    def test_an_instance_without_a_count_is_reported_and_untouched(self):
        for name in ("KEEP", "PROTECT"):
            with self.subTest(missing=name):
                host = _crowded_host()
                with unittest.mock.patch.dict(globals(), {name: ["other=3"]}):
                    self.assertEqual(_main(host), 1)
                self.assertEqual(15, len(host.instances["pi"]["snapshots"]))


if __name__ == "__main__":
    unittest.main()
