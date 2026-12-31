# covers: roles/svc-ai-agent-broker/files/** roles/svc-ai-agent-broker/templates/account.yml.j2 roles/sys-svc-compose/files/shell/kubernetes/await_rules.sh roles/svc-ai-agent-broker/tests/unit/python/** utils/docker/**
from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from jinja2 import Environment, StrictUndefined

from tests.utils.agent_broker import ROLE
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_all_str
from utils.kubernetes.probe import pods as probe_pods

from . import _cluster
from ._cluster import engine, pods

VERBS = {("POST", False): "create", ("GET", False): "list", ("DELETE", True): "delete"}


class PodCase(_cluster.PodCase):
    def setUp(self):
        super().setUp()
        self.backend = self.backend_on(self.cluster)

    def deleted(self):
        return [
            path.rsplit("/", 1)[-1]
            for method, path, _body in self.cluster.calls
            if method == "DELETE"
        ]


class TestManifest(PodCase):
    def setUp(self):
        super().setUp()
        self.detail = self.backend.create(_cluster.spec(), None)
        self.pod = self.cluster.calls[-1][2]

    def test_an_agent_starts_in_the_sandbox_without_a_token_of_the_cluster(self):
        self.assertEqual(self.pod["spec"]["runtimeClassName"], _cluster.RUNTIME)
        self.assertIs(self.pod["spec"]["automountServiceAccountToken"], False)
        self.assertNotIn("serviceAccountName", self.pod["spec"])

    def test_an_agent_mounts_empty_folders_only(self):
        for volume in self.pod["spec"]["volumes"]:
            self.assertEqual({"name", "emptyDir"}, set(volume))

    def test_what_an_agent_writes_is_bounded_but_not_reserved(self):
        (agent,) = self.pod["spec"]["containers"]
        bound = agent["resources"]["limits"]["ephemeral-storage"]
        self.assertEqual(agent["resources"]["requests"]["ephemeral-storage"], "0")
        folders = {
            mount["name"]
            for mount in agent["volumeMounts"]
            if not mount.get("readOnly")
        }
        self.assertEqual(
            {
                volume["name"]: volume["emptyDir"]
                for volume in self.pod["spec"]["volumes"]
                if volume["name"] in folders
            },
            {name: {"sizeLimit": bound} for name in folders},
        )

    def test_the_pod_reaps_what_the_tools_of_an_agent_leave_behind(self):
        self.assertIs(self.pod["spec"]["shareProcessNamespace"], True)

    def test_every_container_runs_as_the_user_of_the_platform_without_rights(self):
        given = self.pod["spec"]["securityContext"]
        self.assertEqual(
            _cluster.PLATFORMS["hermes"]["user"],
            f"{given['runAsUser']}:{given['runAsGroup']}",
        )
        self.assertTrue(given["runAsNonRoot"])
        app = probe_pods.container("shell:1")["securityContext"]
        for step in (
            *self.pod["spec"]["initContainers"],
            *self.pod["spec"]["containers"],
        ):
            with self.subTest(step["name"]):
                self.assertEqual(step["securityContext"], app)

    def test_the_agent_starts_after_the_rules_and_after_its_key(self):
        self.assertEqual(
            [step["name"] for step in self.pod["spec"]["initContainers"]],
            ["await-rules", "fetch-key"],
        )

    def test_the_key_of_an_agent_stands_nowhere_in_its_pod(self):
        key = self.backend.key_of(self.detail)
        self.assertGreater(len(key), 40)
        self.assertNotIn(key, json.dumps(self.cluster.pods))
        self.assertNotIn("secret", json.dumps(self.pod))

    def test_the_cluster_replaces_nothing_in_a_command_or_a_variable(self):
        (agent,) = self.pod["spec"]["containers"]
        texts = [*agent["command"], *(entry["value"] for entry in agent["env"])]
        for text in texts:
            self.assertNotIn("$", text.replace("$$", ""))
        self.assertIn("$$5 $$(HOME)", texts)

    def test_the_owner_is_kept_as_it_came(self):
        owner = "A/b c=../é"
        detail = self.backend.create(_cluster.spec("agent-hermes-2", owner), None)
        self.assertEqual(self.backend.labels_of(detail)[engine.LABEL_OWNER], owner)


class TestLifecycle(PodCase):
    def test_an_agent_beside_the_sandbox_is_deleted_and_refused(self):
        self.cluster = _cluster.FakeCluster(runtime="")
        with self.assertRaisesRegex(engine.EngineError, f"not '{_cluster.RUNTIME}'"):
            self.backend_on(self.cluster).create(_cluster.spec(), None)
        self.assertEqual(self.deleted(), ["agent-hermes-1-1"])
        self.assertEqual(self.cluster.pods, {})

    def test_an_agent_beside_the_sandbox_is_never_used_though_its_stop_failed(self):
        self.cluster = _cluster.FakeCluster(runtime="", silent=("DELETE",))
        backend = self.backend_on(self.cluster)
        with self.assertRaisesRegex(engine.EngineError, "timed out"):
            backend.create(_cluster.spec(), None)
        self.assertIsNone(backend.find("agent-hermes-1"))
        self.assertIsNone(backend.at("agent-hermes-1", "10.42.0.1"))
        self.cluster.silent = ()
        backend.sweep()
        self.assertEqual(backend._list(), [])

    def test_a_stopped_agent_is_gone(self):
        self.cluster.lingers = 2
        detail = self.backend.create(_cluster.spec(), None)
        self.assertEqual(len(self.backend.list_agents()), 1)
        self.backend.stop(detail)
        self.assertEqual(self.cluster.pods, {})
        self.assertIsNone(self.backend.find("agent-hermes-1"))
        self.assertEqual(self.backend.list_agents(), [])

    def test_the_account_may_do_what_the_broker_calls_and_nothing_else(self):
        self.backend.stop(self.backend.create(_cluster.spec(), None))
        self.backend.sweep()
        text = read_text(str(ROLE / "templates/account.yml.j2"))
        names = {
            "application_id": "svc-broker",
            "AGENT_BROKER_ACCOUNT": "broker",
            "AGENT_BROKER_NAMESPACE": _cluster.NAMESPACE,
        }
        rendered = Environment(undefined=StrictUndefined).from_string(text)  # noqa: S701 - renders YAML, no page
        (role,) = (
            item
            for item in load_yaml_all_str(rendered.render(names))
            if item["kind"] == "Role"
        )
        allowed = {
            (group, resource, verb)
            for rule in role["rules"]
            for group in rule["apiGroups"]
            for resource in rule["resources"]
            for verb in rule["verbs"]
        }
        called = {
            ("", "pods", VERBS[method, path != _cluster.PODS])
            for method, path, _body in self.cluster.calls
        }
        self.assertEqual(allowed, called)

    def test_an_agent_that_does_not_go_is_reported(self):
        self.cluster.lingers = 100
        detail = self.backend.create(_cluster.spec(), None)
        with (
            unittest.mock.patch.object(pods.time, "monotonic", side_effect=[0, 1000]),
            self.assertRaisesRegex(engine.EngineError, "still there"),
        ):
            self.backend.stop(detail)

    def test_a_stop_never_hits_a_later_agent_of_the_same_name(self):
        first = self.backend.create(_cluster.spec(), None)
        self.backend.stop(first)
        self.backend.create(_cluster.spec(), None)
        self.backend.stop(first)
        self.assertIsNotNone(self.backend.find("agent-hermes-1"))

    def test_an_agent_replaces_what_its_predecessor_left(self):
        self.backend.create(_cluster.spec(), None)
        self.cluster.pod_of("agent-hermes-1")["status"]["phase"] = "Failed"
        self.assertIsNone(self.backend.find("agent-hermes-1"))
        detail = self.backend.create(_cluster.spec(), None)
        self.assertEqual(detail["pod"]["metadata"]["uid"], "uid-2")

    def test_an_agent_waits_until_the_quota_has_room_for_it(self):
        self.cluster.full = 3
        detail = self.backend.create(_cluster.spec(), None)
        self.assertEqual(detail["Name"], "agent-hermes-1")
        self.assertEqual(len(self.cluster.pods), 1)

    def test_a_quota_that_stays_used_up_is_reported(self):
        self.cluster.full = 100
        with (
            unittest.mock.patch.object(pods.time, "monotonic", side_effect=[0, 1000]),
            self.assertRaisesRegex(engine.EngineError, "exceeded quota"),
        ):
            self.backend.create(_cluster.spec(), None)

    def test_the_wait_for_the_quota_outlasts_an_agent_that_ends_late(self):
        five_minutes = 300
        for grace in (30, 120):
            with self.subTest(grace=grace):
                cluster = _cluster.FakeCluster(full=1)
                settings = {**_cluster.SETTINGS, "grace": grace}
                with unittest.mock.patch.object(
                    pods.time, "monotonic", side_effect=[0, 2 * grace + five_minutes]
                ):
                    self.backend_on(cluster, settings=settings).create(
                        _cluster.spec(), None
                    )
                self.assertEqual(len(cluster.pods), 1)

    def test_another_refusal_is_reported_at_once(self):
        elsewhere = {**_cluster.SETTINGS, "namespace": "other"}
        backend = self.backend_on(self.cluster, settings=elsewhere)
        with self.assertRaisesRegex(engine.EngineError, "forbidden"):
            backend._placed({})
        self.assertEqual(len(self.cluster.calls), 1)

    def test_a_new_broker_finds_the_agent_and_its_key(self):
        detail = self.backend.create(_cluster.spec(), None)
        found = self.backend_on(self.cluster).find("agent-hermes-1")
        self.assertEqual(
            self.backend.key_of(detail), self.backend_on(self.cluster).key_of(found)
        )

    def test_two_agents_have_two_keys(self):
        first = self.backend.create(_cluster.spec(), None)
        second = self.backend.create(_cluster.spec("agent-hermes-2"), None)
        self.assertNotEqual(self.backend.key_of(first), self.backend.key_of(second))

    def test_the_sweep_takes_what_nobody_reaches_and_nothing_else(self):
        former = self.backend_on(self.cluster, secret="former")
        former.create(_cluster.spec("agent-old"), None)
        self.backend.create(_cluster.spec("agent-ended"), None)
        self.cluster.pod_of("agent-ended")["status"]["phase"] = "Failed"
        self.backend.create(_cluster.spec("agent-live"), None)
        self.assertIsNone(self.backend.find("agent-old"))
        self.backend.sweep()
        self.assertEqual(sorted(self.deleted()), ["agent-ended-2", "agent-old-1"])

    def test_a_pod_without_the_name_of_an_agent_is_none_and_goes(self):
        for name in (None, "", "No_Name"):
            with self.subTest(name=name):
                self.backend.create(_cluster.spec("agent-former"), None)
                labels = self.cluster.pod_of("agent-former")["metadata"]["labels"]
                del labels[pods.LABEL_AGENT]
                if name is not None:
                    labels[pods.LABEL_AGENT] = name
                self.assertEqual(self.backend.list_agents(), [])
                self.backend.sweep()
                self.assertEqual(self.backend._list(), [])

    def test_of_two_pods_of_one_agent_the_sweep_leaves_the_one_in_use(self):
        self.backend.create(_cluster.spec(), None)
        self.backend._placed(self.backend.manifest(_cluster.spec()))
        used = self.backend.find("agent-hermes-1")["pod"]["metadata"]["name"]
        self.assertEqual(len(self.backend.list_agents()), 2)
        self.backend.sweep()
        (left,) = self.backend.list_agents()
        self.assertEqual(left["pod"]["metadata"]["name"], used)


class TestNames(PodCase):
    def test_only_a_dns_label_becomes_the_name_of_a_pod(self):
        for name in (
            "",
            None,
            "Agent",
            "agent_1",
            "-agent",
            "agent-",
            "../secrets",
            "agent/log",
            "agent?x=1",
            "agent\n",
            "a" * 64,
        ):
            with self.subTest(name), self.assertRaises(engine.EngineError):
                pods.checked(name)
        self.assertEqual(pods.checked("a" * 63), "a" * 63)

    def test_a_name_that_is_none_reaches_no_call(self):
        for call in (
            lambda: self.backend.create(_cluster.spec("../secrets/x"), None),
            lambda: self.backend.find("a,metadata.namespace=default"),
            lambda: self.backend.stop(
                {
                    "Name": "agent-hermes-1",
                    "pod": {"metadata": {"name": "../../default/pods/x", "uid": "1"}},
                }
            ),
        ):
            with self.assertRaises(engine.EngineError):
                call()
        self.assertEqual(self.cluster.calls, [])


class TestAddresses(PodCase):
    def setUp(self):
        super().setUp()
        for number in (1, 2):
            self.backend.create(_cluster.spec(f"agent-hermes-{number}"), None)

    def status(self, number):
        return self.cluster.pod_of(f"agent-hermes-{number}")["status"]

    def test_an_agent_is_called_by_the_address_of_its_pod(self):
        self.assertEqual(self.backend.host_of("agent-hermes-2"), "10.42.0.2")

    def test_an_agent_without_a_usable_address_is_not_called(self):
        for address in (None, "", "evil.example", "10.42.0.2/../x", "::1"):
            self.status(1)["podIP"] = address
            with self.subTest(address), self.assertRaises(engine.EngineError):
                self.backend.host_of("agent-hermes-1")
        with self.assertRaises(engine.EngineError):
            self.backend.host_of("agent-hermes-3")

    def test_an_agent_is_known_by_its_own_address_only(self):
        self.assertEqual(
            self.backend.at("agent-hermes-1", "10.42.0.1")["Name"], "agent-hermes-1"
        )
        self.assertIsNone(self.backend.at("agent-hermes-1", "10.42.0.2"))
        self.assertIsNone(self.backend.at("agent-hermes-1", "10.42.0.9"))

    def test_an_address_two_pods_hold_belongs_to_nobody(self):
        self.status(2)["podIP"] = "10.42.0.1"
        for number in (1, 2):
            self.assertIsNone(self.backend.at(f"agent-hermes-{number}", "10.42.0.1"))

    def test_an_agent_that_ends_still_holds_its_address(self):
        self.status(2)["podIP"] = "10.42.0.1"
        self.cluster.lingers = 100
        metadata = self.cluster.pod_of("agent-hermes-2")["metadata"]
        metadata["deletionTimestamp"] = "2020-01-01T00:01:00Z"
        self.assertIsNone(self.backend.at("agent-hermes-1", "10.42.0.1"))
        self.assertIsNone(self.backend.at("agent-hermes-2", "10.42.0.1"))


class TestCluster(unittest.TestCase):
    def test_every_call_carries_the_token_as_it_is_now(self):
        with tempfile.TemporaryDirectory() as folder:
            token = Path(folder) / "token"
            cluster = pods.Cluster("192.0.2.1", "443", folder, timeout=5)
            for value in ("first", "second"):
                token.write_text(f"{value}\n")
                self.assertEqual(
                    cluster.headers(), {"Authorization": f"Bearer {value}"}
                )

    def test_a_cluster_without_a_trusted_certificate_is_not_called(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "token").write_text("token")
            cluster = pods.Cluster("192.0.2.1", "443", folder, timeout=5)
            with self.assertRaises(FileNotFoundError):
                cluster.call("GET", "/api")


if __name__ == "__main__":
    unittest.main()
