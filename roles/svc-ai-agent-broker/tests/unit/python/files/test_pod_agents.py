# covers: roles/svc-ai-agent-broker/files/** roles/sys-svc-compose/files/shell/kubernetes/await_rules.sh roles/svc-ai-agent-broker/tests/unit/python/** tests/utils/agent_broker.py utils/docker/**
from __future__ import annotations

import json
import unittest
import unittest.mock
import urllib.error

from tests.utils.agent_broker import load_module

from . import _cluster

agents = load_module("agents")
pod_agents = load_module("pod_agents", agents=agents)
RELAY_URL = f"{_cluster.BROKER_URL}/llm/v1"


class TestPodAgents(_cluster.PodCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.broker = self.new_broker()

    def new_broker(self):
        """
        Returns:
            A broker that has just started, beside the pods the cluster has.
        """
        broker = pod_agents.PodAgents(
            backend=self.backend_on(self.cluster),
            engine=self.cluster,
            platforms=_cluster.PLATFORMS,
            self_container="self",
            broker_alias="broker",
            relay_url=RELAY_URL,
            model="m",
            context=0,
            idle_stop=True,
            idle_seconds=60,
            max_running=2,
            start_timeout=10,
            queue_timeout=5,
            log=lambda event, **fields: None,
        )
        broker._wait_healthy = lambda platform, name, key: None
        return broker

    def handed(self, owner, address):
        self.broker._callers.clear()
        return self.broker.handover(agents.agent_name("hermes", owner), address)

    def test_each_user_gets_an_agent_and_a_key_of_their_own(self):
        first, key_a = self.broker.ensure("hermes", "a")
        second, key_b = self.broker.ensure("hermes", "b")
        self.assertEqual(
            (first, second), ("http://10.42.0.1:8642", "http://10.42.0.2:8642")
        )
        self.assertNotEqual(key_a, key_b)
        self.assertEqual(self.broker.owner_of_key(key_a), ("a", "hermes"))
        self.assertEqual(self.broker.ensure("hermes", "a"), (first, key_a))
        self.assertEqual(len(self.cluster.pods), 2)

    def test_a_user_stops_only_their_own_agent(self):
        _, key_a = self.broker.ensure("hermes", "a")
        _, key_b = self.broker.ensure("hermes", "b")
        self.broker.stop_owner("hermes", "a")
        (left,) = self.broker.backend.list_agents()
        self.assertEqual(left["Name"], agents.agent_name("hermes", "b"))
        self.assertIsNone(self.broker.owner_of_key(key_a))
        self.assertEqual(self.broker.owner_of_key(key_b), ("b", "hermes"))

    def test_a_new_broker_knows_the_agents_that_run(self):
        address, key = self.broker.ensure("hermes", "a")
        restarted = self.new_broker()
        self.assertEqual(restarted.owner_of_key(key), ("a", "hermes"))
        self.assertEqual(restarted.ensure("hermes", "a"), (address, key))
        self.assertEqual(len(self.cluster.pods), 1)

    def test_an_agent_fetches_its_key_and_its_config(self):
        _, key = self.broker.ensure("hermes", "a")
        line, config = self.handed("a", "10.42.0.1").splitlines()
        self.assertEqual(line, key)
        self.assertEqual(
            json.loads(config),
            {"api_key": key, "base_url": RELAY_URL},
        )

    def test_nobody_else_fetches_the_key_of_an_agent(self):
        self.broker.ensure("hermes", "a")
        self.broker.ensure("hermes", "b")
        self.assertIsNone(self.handed("a", "10.42.0.2"))
        self.assertIsNone(self.handed("a", "10.42.0.77"))
        self.assertIsNone(self.handed("c", "10.42.0.1"))

    def test_a_caller_that_asks_without_pause_does_not_reach_the_cluster(self):
        self.broker.ensure("hermes", "a")
        name = agents.agent_name("hermes", "a")
        self.assertIsNone(self.broker.handover("agent-other", "10.42.0.1"))
        calls = len(self.cluster.calls)
        self.assertIsNone(self.broker.handover(name, "10.42.0.1"))
        self.assertEqual(len(self.cluster.calls), calls)

    def test_a_caller_is_forgotten_after_its_pause(self):
        with unittest.mock.patch.object(
            pod_agents.time, "monotonic", side_effect=[10, 10.5, 12]
        ):
            asked = [
                self.broker._calls_too_often(address)
                for address in ("10.42.0.1", "10.42.0.1", "10.42.0.2")
            ]
        self.assertEqual(asked, [False, True, False])
        self.assertEqual(list(self.broker._callers), ["10.42.0.2"])

    def test_an_idle_agent_is_deleted_and_the_next_request_starts_another(self):
        self.broker.ensure("hermes", "a")
        self.idle(self.broker)
        self.broker.reap()
        self.assertEqual(self.cluster.pods, {})
        address, _ = self.broker.ensure("hermes", "a")
        self.assertEqual(address, "http://10.42.0.2:8642")

    def idle(self, broker):
        """
        Args:
            broker: whose agents nobody has used since before the idle time.
        """
        for name in broker._last_used:
            broker._last_used[name] -= broker.idle_seconds + 1

    def test_a_new_broker_deletes_no_agent_it_has_not_seen_idle_itself(self):
        self.broker.ensure("hermes", "a")
        restarted = self.new_broker()
        restarted.reap()
        self.assertEqual(len(self.cluster.pods), 1)
        self.idle(restarted)
        restarted.reap()
        self.assertEqual(self.cluster.pods, {})

    def test_an_agent_on_a_lost_server_does_not_keep_its_user_out(self):
        first, _ = self.broker.ensure("hermes", "a")
        self.cluster.lose(agents.agent_name("hermes", "a"))
        second, key = self.broker.ensure("hermes", "a")
        self.assertNotEqual(first, second)
        self.assertEqual(self.broker.owner_of_key(key), ("a", "hermes"))

    def test_an_agent_lost_while_its_user_waits_is_replaced_at_once(self):
        first, _ = self.broker.ensure("hermes", "a")
        del self.broker._wait_healthy
        healthy = unittest.mock.MagicMock()
        healthy.__enter__.return_value.status = 200

        def answer(request, timeout):
            if request.full_url.startswith(first):
                self.cluster.lose(agents.agent_name("hermes", "a"))
                raise urllib.error.URLError("no route to host")
            return healthy

        with (
            unittest.mock.patch.object(agents.urllib.request, "urlopen", answer),
            unittest.mock.patch.object(agents.time, "sleep"),
        ):
            second, key = self.broker.ensure("hermes", "a")
        self.assertNotEqual(first, second)
        self.assertEqual(self.broker.owner_of_key(key), ("a", "hermes"))

    def test_the_key_of_a_lost_agent_opens_nothing(self):
        _, key_a = self.broker.ensure("hermes", "a")
        _, key_b = self.broker.ensure("hermes", "b")
        self.cluster.lose(agents.agent_name("hermes", "a"))
        self.broker.reap()
        self.assertIsNone(self.broker.owner_of_key(key_a))
        self.assertEqual(self.broker.owner_of_key(key_b), ("b", "hermes"))

    def test_a_user_without_the_right_is_refused_though_the_stop_fails(self):
        _, key = self.broker.ensure("hermes", "a")
        logged = []
        self.broker.log = lambda event, **fields: logged.append(event)
        self.cluster.lingers = 10**6
        with unittest.mock.patch.object(
            pod_agents.time, "monotonic", side_effect=[0, 1000, 2000, 3000]
        ):
            self.broker.stop_owner("hermes", "a")
        self.assertEqual(logged, ["stop_failed"])
        self.assertNotIn(key, self.broker._keys)

    def test_a_stop_the_cluster_did_not_take_is_repeated(self):
        for silent in ("DELETE", "GET"):
            with self.subTest(silent):
                _, key = self.broker.ensure("hermes", "a")
                self.cluster.silent = (silent,)
                self.broker.stop_owner("hermes", "a")
                self.cluster.silent = ()
                self.assertEqual(len(self.cluster.pods), 1)
                self.assertEqual(self.broker.owner_of_key(key), None)
                self.assertIsNone(self.handed("a", self.address_of("a")))
                self.broker.idle_stop = False
                self.broker.reap()
                self.assertEqual(self.broker.backend._list(), [])

    def test_a_stop_that_failed_does_not_hit_a_user_who_may_have_the_agent_again(self):
        first = self.broker.ensure("hermes", "a")
        self.cluster.silent = ("DELETE",)
        self.broker.stop_owner("hermes", "a")
        self.cluster.silent = ()
        self.assertEqual(self.broker.ensure("hermes", "a"), first)
        self.broker.reap()
        self.assertEqual(self.broker.ensure("hermes", "a"), first)

    def test_one_stop_that_fails_again_keeps_no_other_agent_alive(self):
        for owner in ("a", "b"):
            self.broker.ensure("hermes", owner)
        self.cluster.silent = ("DELETE",)
        for owner in ("a", "b"):
            self.broker.stop_owner("hermes", owner)
        self.cluster.silent = ()
        kept = agents.agent_name("hermes", "a")
        delete = self.broker.backend.delete

        def refuse(detail):
            if detail["Name"] == kept:
                raise _cluster.engine.EngineError("timed out")
            delete(detail)

        with unittest.mock.patch.object(self.broker.backend, "delete", refuse):
            self.broker.reap()
        (left,) = self.broker.backend._list()
        self.assertEqual(left["metadata"]["labels"][_cluster.pods.LABEL_AGENT], kept)
        self.broker.reap()
        self.assertEqual(self.broker.backend._list(), [])

    def test_the_key_opens_nothing_while_the_stop_is_waited_for(self):
        _, key = self.broker.ensure("hermes", "a")
        self.assertIn(key, self.broker._keys)
        seen = []
        with unittest.mock.patch.object(
            self.broker.backend,
            "await_end",
            lambda detail: seen.append(self.broker.owner_of_key(key)),
        ):
            self.broker.stop_owner("hermes", "a")
        self.assertEqual(seen, [None])

    def address_of(self, owner):
        """
        Args:
            owner: whose agent is asked for.

        Returns:
            The address its pod has in the cluster.
        """
        name = agents.agent_name("hermes", owner)
        return self.cluster.pod_of(name)["status"]["podIP"]

    def test_the_wait_for_an_agent_outlasts_a_pod_without_an_address(self):
        self.broker.ensure("hermes", "a")
        name = agents.agent_name("hermes", "a")
        self.cluster.pod_of(name)["status"].pop("podIP")
        del self.broker._wait_healthy
        with (
            unittest.mock.patch.object(
                agents.time, "monotonic", side_effect=[0, 0, 100]
            ),
            unittest.mock.patch.object(agents.time, "sleep"),
            self.assertRaisesRegex(TimeoutError, "no address yet"),
        ):
            self.broker._wait_healthy("hermes", name, "k")


if __name__ == "__main__":
    unittest.main()
