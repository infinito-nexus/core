# covers: roles/sys-ctl-mtn-cert-renew/** roles/svc-prx-openresty/meta/services.yml utils/kubernetes/**
from __future__ import annotations

import base64
import contextlib
import importlib.util
import io
import json
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from typing import Any

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.kubernetes.folder import survey
from utils.kubernetes.model import Context
from utils.kubernetes.render import render
from utils.kubernetes.rights import declared_rights
from utils.kubernetes.written import FOLDER_LIMIT, written_files
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._cluster import TARGET, Clock, Cluster, Killed, RefusedError
from .test_unit_text import limits

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-mtn-cert-renew/files/python/script.py"
ROLE = "svc-prx-openresty"
SERVICES = load_yaml_any(str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES))

_SPEC = importlib.util.spec_from_file_location("cert_renew_script", SCRIPT)
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)

CRASH = {
    "conditions": [
        {"type": "PodScheduled", "status": "True"},
        {"type": "ContainersReady", "status": "False"},
        {"type": "Ready", "status": "False"},
    ],
    "containerStatuses": [{"state": {"waiting": {"reason": "CrashLoopBackOff"}}}],
}
BETWEEN_TWO_ENDS = {
    **CRASH,
    "containerStatuses": [
        {"state": {"running": {}}, "lastState": {"terminated": {"exitCode": 1}}}
    ],
}
NO_ROOM = {
    "conditions": [
        {"type": "PodScheduled", "status": "False", "message": "Insufficient memory"},
        {"type": "Ready", "status": "False"},
    ]
}


class SlowCluster(Cluster):
    """Refuses each step for almost a minute, then takes its time for each call."""

    clock = Clock()
    quiet_until = 0.0

    def __call__(self, arguments: list[str], data: str | None = None) -> str:
        if self.clock.now < self.quiet_until:
            raise RefusedError(f"kubectl {arguments[0]}: no leader")
        self.clock.now += _MOD.ANSWER_SECONDS
        if arguments[1] != TARGET:
            pause = _MOD.INSIST_SECONDS - _MOD.POLL_SECONDS
            self.quiet_until = self.clock.now + pause
        return super().__call__(arguments, data)


class RenewalCase(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.live = Path(scratch.name) / "live"
        self.archive = Path(scratch.name) / "archive"
        self.state = Path(scratch.name) / "state.json"
        self.write("old")

    def write(self, serial: str) -> None:
        for name, kind in (("fullchain", "certificate"), ("privkey", "key")):
            stored = self.archive / "app.example" / f"{name}-{serial}.pem"
            stored.parent.mkdir(parents=True, exist_ok=True)
            stored.write_text(f"{kind} {serial}")
            stored.chmod(0o600)
            link = self.live / "app.example" / f"{name}.pem"
            link.parent.mkdir(parents=True, exist_ok=True)
            link.unlink(missing_ok=True)
            link.symlink_to(stored)

    def deployed(self) -> list[dict[str, Any]]:
        folder = f"{self.live}/"
        model = {
            "services": {
                "openresty": {
                    "image": "openresty:1",
                    "deploy": {"mode": "global"},
                    "cpus": 1,
                    "mem_limit": "256m",
                    "mem_reservation": "128m",
                    "volumes": [f"{folder}:{folder}:ro"],
                }
            }
        }
        context = Context(
            role=ROLE,
            volumes={},
            written=lambda path: written_files(
                survey(Path(path), FOLDER_LIMIT, [path, str(self.archive)])
            ),
            pids_limit=4096,
            node_loss_seconds=60,
            entry=ROLE,
            closed_ranges=(),
            dns_rule={},
            rights=declared_rights(ROLE, {"openresty": SERVICES["openresty"]}),
        )
        return render(model, context).manifests()

    def run_unit(self, cluster: Cluster, *work: Any) -> tuple[int, str, str]:
        """
        Args:
            cluster: answers kubectl.
            work: what happens while the program waits, beside the rollout.

        Returns:
            The exit code of the program, its output and its errors.
        """

        def call(arguments: list[str], data: str | None = None) -> str:
            try:
                return cluster(arguments, data)
            except RefusedError as exc:
                raise _MOD.RenewalError(str(exc)) from exc

        output, errors = io.StringIO(), io.StringIO()
        cluster.clock = Clock(cluster.roll, *work)
        with (
            unittest.mock.patch.object(_MOD, "kubectl", return_value=call),
            unittest.mock.patch.object(_MOD, "time", cluster.clock),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(errors),
        ):
            code = _MOD.main(self.options("--kubectl=kubectl"))
        cluster.roll()
        return code, output.getvalue(), errors.getvalue()

    def options(self, *more: str) -> list[str]:
        given = {"role": ROLE, "workload": "openresty", "timeout": limits()[0]}
        given["folder"] = f"{self.live}/"
        given["archive"] = str(self.archive)
        given["state"] = str(self.state)
        return [*(f"--{name}={value}" for name, value in given.items()), *more]

    def assert_serves(self, cluster: Cluster, *servers: str) -> None:
        asked = self.named(self.deployed())
        serving = cluster.serving()
        self.assertEqual(
            dict.fromkeys(servers, asked), {name: serving[name] for name in servers}
        )

    @staticmethod
    def named(manifests: list[dict[str, Any]]) -> list[str]:
        return [
            item["metadata"]["name"] for item in manifests if item["kind"] == "Secret"
        ]


class TestSixCases(RenewalCase):
    def test_a_renewed_certificate_reaches_every_server(self) -> None:
        cluster = Cluster(self.deployed())
        before = cluster.secrets()
        self.write("new")
        self.assertEqual(
            (0, "The proxy serves the new certificates.\n", ""), self.run_unit(cluster)
        )
        self.assert_serves(cluster, "node-1", "node-2", "node-3")
        self.assertTrue(before.isdisjoint(cluster.secrets()))

    def test_a_lost_server_is_named_and_the_others_get_the_certificate(self) -> None:
        for withdrawn in ((), ("ContainersReady",)):
            with self.subTest(withdrawn=withdrawn):
                self.write("old")
                cluster = Cluster(self.deployed())
                before = cluster.secrets()
                cluster.notice("node-2", *withdrawn)
                self.write("new")
                code, output, errors = self.run_unit(cluster)
                self.assertEqual(0, code)
                self.assertEqual("The proxy serves the new certificates.\n", output)
                self.assertRegex(errors, r"^<4>No answer from node-2\. ")
                self.assert_serves(cluster, "node-1", "node-3")
                self.assertLess(before, cluster.secrets())

    def test_a_server_that_comes_back_ends_the_warning(self) -> None:
        cluster = Cluster(self.deployed())
        cluster.notice("node-2")
        self.write("new")
        self.run_unit(cluster)
        self.assertRegex(self.run_unit(cluster)[2], r"^<4>No answer from node-2\. ")
        cluster.come_back("node-2")
        self.assertEqual((0, "Nothing is new.\n", ""), self.run_unit(cluster))
        self.assert_serves(cluster, "node-1", "node-2", "node-3")

    def test_a_new_pod_that_does_not_start_brings_the_old_one_back(self) -> None:
        for fault, reason in (
            (CRASH, "CrashLoopBackOff"),
            (BETWEEN_TWO_ENDS, "exit code 1"),
            (NO_ROOM, "Insufficient"),
        ):
            for lost in ((), ("node-3",)):
                with self.subTest(reason=reason, lost=lost):
                    self.write("old")
                    cluster = Cluster(self.deployed())
                    secrets = cluster.secrets()
                    pods = cluster.objects[TARGET]["spec"]
                    for server in lost:
                        cluster.notice(server)
                    cluster.faults["node-1"] = fault
                    self.write("new")
                    code, output, errors = self.run_unit(cluster)
                    self.assertEqual((1, ""), (code, output))
                    self.assertRegex(errors, f"node-1: .*{reason}")
                    self.assertIn(
                        "the proxy returns to the certificates from before", errors
                    )
                    self.assertEqual(pods, cluster.objects[TARGET]["spec"])
                    self.assertEqual(secrets, cluster.secrets())

    def test_a_killed_run_is_finished_by_the_next_one(self) -> None:
        for moment in (
            ("apply", 1),
            ("get", 3),
            ("apply", 2),
            ("get", 4),
            ("delete", 1),
        ):
            with self.subTest(moment=moment):
                self.write("old")
                cluster = Cluster(self.deployed())
                before = cluster.secrets()
                self.write("new")
                cluster.kill_on = moment
                with self.assertRaises(Killed):
                    self.run_unit(cluster)
                cluster.kill_on = None
                code, _output, errors = self.run_unit(cluster)
                self.assertEqual((0, ""), (code, errors))
                self.assert_serves(cluster, "node-1", "node-2", "node-3")
                self.assertEqual(moment[0] == "delete", before < cluster.secrets())

    def test_a_killed_run_is_taken_back_when_its_pods_do_not_start(self) -> None:
        cluster = Cluster(self.deployed())
        secrets = cluster.secrets()
        pods = cluster.objects[TARGET]["spec"]
        cluster.faults["node-2"] = CRASH
        self.write("new")
        cluster.kill_on = ("get", 6)
        with self.assertRaises(Killed):
            self.run_unit(cluster)
        self.assertNotEqual(pods, cluster.objects[TARGET]["spec"])
        cluster.kill_on = None
        code, _output, errors = self.run_unit(cluster)
        self.assertEqual(1, code)
        self.assertRegex(errors, "node-2: .*CrashLoopBackOff")
        self.assertEqual(pods, cluster.objects[TARGET]["spec"])
        self.assertEqual(secrets, cluster.secrets())

    def test_the_same_certificate_only_reads(self) -> None:
        cluster = Cluster(self.deployed())
        before = json.loads(json.dumps(cluster.objects))
        self.assertEqual((0, "Nothing is new.\n", ""), self.run_unit(cluster))
        self.assertEqual(before, cluster.objects)
        self.assertEqual({"get"}, set(cluster.verbs()))


class TestRollout(RenewalCase):
    def test_the_next_deploy_finds_nothing_to_change(self) -> None:
        cluster = Cluster(self.deployed())
        self.write("new")
        self.run_unit(cluster)
        after = json.loads(json.dumps(cluster.objects))
        for item in self.deployed():
            cluster.store(item)
        self.assertEqual(after, cluster.objects)

    def test_a_lost_server_without_any_pod_left_is_named_until_it_is_back(
        self,
    ) -> None:
        cluster = Cluster(self.deployed())
        self.run_unit(cluster)
        cluster.notice("node-2")
        cluster.pods["node-2"] = []
        for serial in ("new", "newer"):
            self.write(serial)
            code, output, errors = self.run_unit(cluster)
            self.assertEqual(0, code)
            self.assertEqual("The proxy serves the new certificates.\n", output)
            self.assertRegex(errors, r"^<4>No answer from node-2\. ")
            self.assert_serves(cluster, "node-1", "node-3")
        cluster.come_back("node-2")
        self.assertEqual((0, "Nothing is new.\n", ""), self.run_unit(cluster))
        self.assert_serves(cluster, "node-1", "node-2", "node-3")

    def test_the_slowest_run_ends_before_systemd_ends_it(self) -> None:
        cluster = SlowCluster(self.deployed())
        pods = cluster.objects[TARGET]["spec"]
        cluster.faults = dict.fromkeys(cluster.pods, CRASH)
        self.write("new")
        self.assertEqual(1, self.run_unit(cluster)[0])
        self.assertEqual(pods, cluster.objects[TARGET]["spec"])
        self.assertLess(cluster.clock.now, limits()[1])

    def test_a_killed_run_is_taken_back_when_no_old_pod_is_left(self) -> None:
        cluster = Cluster(self.deployed())
        pods, secrets = cluster.objects[TARGET]["spec"], cluster.secrets()
        cluster.faults = dict.fromkeys(cluster.pods, CRASH)
        self.write("new")
        cluster.kill_on = ("get", 8)
        with self.assertRaises(Killed):
            self.run_unit(cluster)
        cluster.kill_on = None
        for own in cluster.pods.values():
            own[0]["status"] = CRASH
        cluster.roll()
        self.assertEqual(
            [], [name for own in cluster.serving().values() for name in own]
        )
        code, _output, errors = self.run_unit(cluster)
        self.assertEqual(1, code)
        self.assertIn("the proxy returns to the certificates from before", errors)
        self.assertEqual(pods, cluster.objects[TARGET]["spec"])
        self.assertEqual(secrets, cluster.secrets())

    def test_a_killed_run_is_taken_back_beside_a_new_pod_that_is_ready(self) -> None:
        cluster = Cluster(self.deployed())
        pods = cluster.objects[TARGET]["spec"]
        cluster.faults["node-2"] = CRASH
        self.write("new")
        cluster.kill_on = ("get", 8)
        with self.assertRaises(Killed):
            self.run_unit(cluster)
        cluster.kill_on = None
        self.assert_serves(cluster, "node-1")
        cluster.pods["node-2"][0]["status"] = CRASH
        cluster.notice("node-3")
        self.assertEqual(1, self.run_unit(cluster)[0])
        self.assertEqual(pods, cluster.objects[TARGET]["spec"])

    def test_a_deploy_after_a_killed_run_leaves_nothing_to_do(self) -> None:
        cluster = Cluster(self.deployed())
        self.write("new")
        cluster.kill_on = ("get", 6)
        with self.assertRaises(Killed):
            self.run_unit(cluster)
        cluster.kill_on = None
        self.write("newer")
        for item in self.deployed():
            cluster.store(item)
        for _server in cluster.pods:
            cluster.roll()
            cluster.roll()
        self.assertEqual((0, "Nothing is new.\n", ""), self.run_unit(cluster))

    def test_a_failed_run_keeps_the_names_of_the_servers(self) -> None:
        cluster = Cluster(self.deployed())
        self.run_unit(cluster)
        cluster.notice("node-2")
        cluster.pods["node-2"] = []
        cluster.faults["node-1"] = CRASH
        self.write("new")
        self.assertEqual(1, self.run_unit(cluster)[0])
        cluster.faults = {}
        code, _output, errors = self.run_unit(cluster)
        self.assertEqual(0, code)
        self.assertRegex(errors, r"^<4>No answer from node-2\. ")

    def test_numbers_from_before_the_change_are_not_trusted(self) -> None:
        cluster = Cluster(self.deployed())
        looks, roll = iter(range(1000)), cluster.roll
        cluster.roll = lambda: next(looks) > 3 and roll()
        self.write("new")
        self.assertEqual((0, ""), self.run_unit(cluster)[::2])
        self.assert_serves(cluster, "node-1", "node-2", "node-3")

    def test_an_old_secret_that_is_gone_already_is_no_warning(self) -> None:
        cluster = Cluster(self.deployed())
        before = cluster.secrets()
        self.write("new")

        def clean() -> None:
            for name in before:
                cluster.objects.pop(name, None)

        self.assertEqual((0, ""), self.run_unit(cluster, clean)[::2])

    def test_a_server_whose_only_pod_crashes_is_no_success(self) -> None:
        cluster = Cluster(self.deployed())
        cluster.pods["node-2"][0]["status"] = CRASH
        cluster.report()
        code, output, errors = self.run_unit(cluster)
        self.assertEqual((1, ""), (code, output))
        self.assertRegex(errors, "node-2: .*CrashLoopBackOff")

    def test_a_pod_that_crashes_between_two_reads_is_no_lost_server(self) -> None:
        cluster = Cluster(self.deployed())
        crashed = cluster.pods["node-2"][0]
        healthy, crashed["status"] = crashed["status"], CRASH

        def recover() -> None:
            crashed["status"] = healthy

        self.assertEqual((0, ""), self.run_unit(cluster, recover)[::2])

    def test_a_deploy_with_other_files_is_no_success_of_this_run(self) -> None:
        cluster = Cluster(self.deployed())
        looks = iter(range(1000))
        self.write("new")

        def deploy() -> None:
            if next(looks) == 1:
                self.write("newer")
                for item in self.deployed():
                    cluster.store(item)

        code, _output, errors = self.run_unit(cluster, deploy)
        self.assertEqual(1, code)
        self.assertIn("a deploy changed the proxy meanwhile", errors)
        self.assert_serves(cluster, "node-1", "node-2", "node-3")

    def test_a_server_that_dies_during_the_rollout_is_passed_over(self) -> None:
        cluster = Cluster(self.deployed())
        cluster.off.add("node-1")
        looks = iter(range(20))
        self.write("new")

        def notice_late() -> None:
            if next(looks) == 9:
                cluster.notice("node-1")

        code, _output, errors = self.run_unit(cluster, notice_late)
        self.assertEqual(0, code)
        self.assertRegex(errors, r"^<4>No answer from node-1\. ")
        self.assert_serves(cluster, "node-2", "node-3")

    def test_an_api_that_is_silent_for_a_moment_stops_no_rollout(self) -> None:
        cluster = Cluster(self.deployed())
        self.write("new")

        def fall_silent() -> None:
            cluster.silent = 1 if len(cluster.calls) < 10 else 0

        self.assertEqual(0, self.run_unit(cluster, fall_silent)[0])
        self.assert_serves(cluster, "node-1", "node-2", "node-3")

    def test_a_call_that_is_refused_once_is_made_again(self) -> None:
        for call in (
            ("get", 1),
            ("get", 2),
            ("apply", 1),
            ("get", 3),
            ("apply", 2),
            ("delete", 1),
        ):
            with self.subTest(call=call):
                self.write("old")
                cluster = Cluster(self.deployed())
                before = cluster.secrets()
                cluster.refused = {call}
                self.write("new")
                self.assertEqual(
                    (0, "The proxy serves the new certificates.\n", ""),
                    self.run_unit(cluster),
                )
                self.assert_serves(cluster, "node-1", "node-2", "node-3")
                self.assertTrue(before.isdisjoint(cluster.secrets()))

    def test_a_status_that_changes_after_the_look_stops_nothing(self) -> None:
        cluster = Cluster(self.deployed())
        cluster.busy = 3
        self.write("new")
        self.assertEqual((0, ""), self.run_unit(cluster)[::2])
        self.assertGreater(cluster.verbs().count("apply"), 2)
        self.assert_serves(cluster, "node-1", "node-2", "node-3")

    def test_secrets_nobody_may_delete_are_a_warning(self) -> None:
        cluster = Cluster(self.deployed())
        before = cluster.secrets()
        cluster.refused = {("delete", count) for count in range(1, 100)}
        self.write("new")
        code, output, errors = self.run_unit(cluster)
        self.assertEqual(
            (0, "The proxy serves the new certificates.\n"), (code, output)
        )
        self.assertRegex(errors, r"^<4>Unused Secrets stay until the next deploy: ")
        self.assertLess(before, cluster.secrets())

    def test_the_way_back_survives_a_refused_call(self) -> None:
        for call in (("apply", 3), ("delete", 1)):
            with self.subTest(call=call):
                self.write("old")
                cluster = Cluster(self.deployed())
                pods, secrets = cluster.objects[TARGET]["spec"], cluster.secrets()
                cluster.faults["node-1"] = CRASH
                cluster.refused = {call}
                self.write("new")
                code, _output, errors = self.run_unit(cluster)
                self.assertEqual(1, code)
                self.assertIn(
                    "the proxy returns to the certificates from before", errors
                )
                self.assertEqual(pods, cluster.objects[TARGET]["spec"])
                self.assertEqual(secrets, cluster.secrets())

    def test_a_way_back_that_stays_refused_is_taken_by_the_next_run(self) -> None:
        cluster = Cluster(self.deployed())
        pods = cluster.objects[TARGET]["spec"]
        cluster.faults["node-1"] = CRASH
        cluster.refused = {("apply", count) for count in range(3, 100)}
        self.write("new")
        code, _output, errors = self.run_unit(cluster)
        self.assertEqual(1, code)
        self.assertIn("not put back, the next run tries again", errors)
        cluster.refused = set()
        code, _output, errors = self.run_unit(cluster)
        self.assertEqual(1, code)
        self.assertIn("the proxy returns to the certificates from before", errors)
        self.assertEqual(pods, cluster.objects[TARGET]["spec"])

    def test_a_server_the_cluster_wants_but_has_no_pod_for_is_waited_for(self) -> None:
        cluster = Cluster(self.deployed())
        cluster.pods["node-4"] = []
        cluster.report()
        self.assertEqual(0, self.run_unit(cluster)[0])
        self.assert_serves(cluster, "node-1", "node-2", "node-3", "node-4")

    def test_no_server_that_answers_is_a_failure(self) -> None:
        cluster = Cluster(self.deployed())
        for server in tuple(cluster.pods):
            cluster.notice(server)
        code, _output, errors = self.run_unit(cluster)
        self.assertEqual(1, code)
        self.assertIn("no server with a pod of the proxy answers", errors)

    def test_a_third_certificate_after_a_killed_run_goes_back_to_a_proven_one(
        self,
    ) -> None:
        cluster = Cluster(self.deployed())
        pods = cluster.objects[TARGET]["spec"]
        cluster.faults = dict.fromkeys(cluster.pods, CRASH)
        self.write("second")
        cluster.kill_on = ("get", 5)
        with self.assertRaises(Killed):
            self.run_unit(cluster)
        cluster.kill_on = None
        self.write("third")
        self.assertEqual(1, self.run_unit(cluster)[0])
        self.assertEqual(pods, cluster.objects[TARGET]["spec"])


class TestLimits(RenewalCase):
    def test_a_silent_cluster_keeps_the_old_certificate(self) -> None:
        cluster = Cluster(self.deployed())
        cluster.silent = 1000
        before = json.loads(json.dumps(cluster.objects))
        self.write("new")
        code, _output, errors = self.run_unit(cluster)
        self.assertEqual(1, code)
        self.assertIn("connection refused", errors)
        self.assertEqual(before, cluster.objects)

    def test_a_faster_deploy_is_left_alone(self) -> None:
        cluster = Cluster(self.deployed())
        proxy = _MOD.Proxy(cluster, ROLE, "openresty", 480)
        held = proxy.read()["spec"]["template"]["spec"]["volumes"][0]
        older, refused = (
            {**held, "projected": {"sources": [{"secret": {"name": name}}]}}
            for name in ("older", "refused")
        )
        before = json.loads(json.dumps(cluster.objects))
        self.assertIn("a deploy", _MOD.put_back(proxy, older, refused))
        self.assertEqual(before, cluster.objects)

    def test_a_deploy_that_mounted_the_same_certificate_first_stays(self) -> None:
        cluster = Cluster(self.deployed())
        proxy = _MOD.Proxy(cluster, ROLE, "openresty", 480)
        old = proxy.read()["spec"]["template"]["spec"]["volumes"][0]
        self.write("new")
        for item in self.deployed():
            cluster.store(item)
        new = proxy.read()["spec"]["template"]["spec"]["volumes"][0]
        before = json.loads(json.dumps(cluster.objects))
        self.assertTrue(proxy.swap(old, new))
        self.assertEqual(before, cluster.objects)

    def test_a_change_made_on_an_older_look_is_refused(self) -> None:
        cluster = Cluster(self.deployed())
        proxy = _MOD.Proxy(cluster, ROLE, "openresty", 480)
        stale = proxy.read()
        old = stale["spec"]["template"]["spec"]["volumes"][0]
        self.write("new")
        for item in self.deployed():
            cluster.store(item)
        before = json.loads(json.dumps(cluster.objects))
        with self.assertRaisesRegex(RefusedError, "modified"):
            proxy.mount(stale, old)
        self.assertEqual(before, cluster.objects)

    def test_a_lost_certificate_is_not_taken_from_the_proxy(self) -> None:
        cluster = Cluster(self.deployed())
        before = json.loads(json.dumps(cluster.objects))
        shutil.rmtree(self.live / "app.example")
        (self.live / "README").write_text("written by certbot")
        code, _output, errors = self.run_unit(cluster)
        self.assertEqual(1, code)
        self.assertIn("lost app.example/fullchain", errors)
        self.assertEqual(before, cluster.objects)

    def test_an_empty_folder_never_reaches_the_cluster(self) -> None:
        cluster = Cluster(self.deployed())
        shutil.rmtree(self.live)
        self.live.mkdir()
        code, _output, errors = self.run_unit(cluster)
        self.assertEqual(1, code)
        self.assertIn("holds no certificate", errors)
        self.assertEqual([], cluster.calls)

    def test_no_key_is_an_argument(self) -> None:
        cluster = Cluster(self.deployed())
        self.write("new")
        self.run_unit(cluster)
        words = json.dumps(cluster.calls)
        self.assertNotIn("key new", words)
        self.assertNotIn("data", words)

    def test_the_proxy_reads_the_keys_without_root(self) -> None:
        pod = next(
            item["spec"]["template"]["spec"]
            for item in self.deployed()
            if item["kind"] == "DaemonSet"
        )
        account = pod["containers"][0]["securityContext"]
        self.assertTrue(account["runAsNonRoot"])
        self.assertEqual(account["runAsGroup"], pod["securityContext"]["fsGroup"])


class TestMain(RenewalCase):
    def test_a_kubectl_that_hangs_is_ended(self) -> None:
        with (
            unittest.mock.patch.object(_MOD, "ANSWER_SECONDS", 0.05),
            self.assertRaisesRegex(_MOD.RenewalError, "get: no answer in 0.05 seconds"),
        ):
            _MOD.kubectl(["sh", "-c", "exec sleep 60"])(["get"])

    def test_a_damaged_memory_names_its_file(self) -> None:
        cluster = Cluster(self.deployed())
        before = json.loads(json.dumps(cluster.objects))
        self.state.write_text("{")
        self.write("new")
        code, _output, errors = self.run_unit(cluster)
        self.assertEqual(1, code)
        self.assertIn(f"{self.state} is damaged, delete it", errors)
        self.assertEqual(before, cluster.objects)

    def test_the_memory_holds_no_key(self) -> None:
        cluster = Cluster(self.deployed())
        cluster.faults["node-1"] = CRASH
        self.write("new")
        self.run_unit(cluster)
        known = self.state.read_text()  # nocheck: cache-read - tempdir fixture
        self.assertIn("privkey.pem", known)
        for key in ("key new", "key old"):
            self.assertNotIn(key, known)
            self.assertNotIn(base64.b64encode(key.encode()).decode(), known)

    def test_a_missing_kubectl_fails_the_unit(self) -> None:
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            code = _MOD.main(self.options("--kubectl=/missing/kubectl"))
        self.assertEqual(1, code)
        self.assertIn("kubectl", errors.getvalue())

    def test_a_link_out_of_both_folders_reaches_no_pod(self) -> None:
        foreign = self.state.with_name("shadow")
        foreign.write_text("not a certificate")
        (self.live / "app.example" / "extra.pem").symlink_to(foreign)
        errors = io.StringIO()
        with (
            unittest.mock.patch.object(_MOD, "kubectl") as made,
            contextlib.redirect_stderr(errors),
        ):
            code = _MOD.main(self.options("--kubectl=kubectl"))
        self.assertEqual(1, code)
        self.assertIn("extra.pem leads out", errors.getvalue())
        made.return_value.assert_not_called()

    def test_account_and_kubeconfig_reach_kubectl(self) -> None:
        with (
            unittest.mock.patch.object(_MOD, "kubectl") as made,
            unittest.mock.patch.object(_MOD, "renew", return_value=(False, "")),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            _MOD.main(
                self.options(
                    "--kubectl=kubectl",
                    "--kubeconfig=/etc/customer.yaml",
                    "--account=renewer",
                )
            )
        made.assert_called_once_with(
            ["kubectl", "--kubeconfig=/etc/customer.yaml", "--as=renewer"]
        )


if __name__ == "__main__":
    unittest.main()
