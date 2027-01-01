# covers: roles/svc-db-mariadb/** roles/sys-svc-engine/** roles/sys-svc-compose/templates/kubernetes/** roles/sys-svc-compose/tasks/utils/kubernetes/engine/** roles/sys-svc-compose/meta/services.yml plugins/lookup/network_consumers.py utils/kubernetes/backup/central.py utils/kubernetes/engines.py utils/roles/db/mariadb_cluster.py utils/roles/db/logins.py utils/roles/db/cluster/** utils/roles/db/kubernetes.py
from __future__ import annotations

import configparser
import copy
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import time
import unittest
import unittest.mock as mock
from functools import partial
from pathlib import Path
from typing import Any

from utils import PROJECT_ROOT
from utils.kubernetes.backup.central import operated_by
from utils.kubernetes.backup.settings import Place
from utils.kubernetes.engines import ENGINES
from utils.kubernetes.model import SERVICE_LABEL
from utils.kubernetes.stack import PART_LABEL
from utils.roles.db.cluster.objects import SETTINGS_MARK
from utils.roles.db.cluster.proxy import PROXY
from utils.roles.db.mariadb_cluster import empty_notes

from ._engine import rendered, server, tasks, value
from ._render import _trusted

ROLE = "svc-db-mariadb"
RELAY = PROJECT_ROOT / "roles" / ROLE / "files/python/seed_relay.py"
FOUND = {"engine_image_held": "engine:one", "engine_held": [], "mariadb_lost": []}
ENGINE = (
    "{{ application_id | mariadb_engine_manifests("
    "MARIADB_CLUSTER_SETTINGS | combine(MARIADB_CLUSTER_FOUND)) }}"
)
WAITING = (
    "{{ application_id | mariadb_held_back("
    "MARIADB_CLUSTER_SETTINGS | combine(MARIADB_CLUSTER_FOUND)) }}"
)
CONSUMER = "{{ application_id | mariadb_consumer_manifests(app) }}"
APP = {
    "application": "web-app-wordpress",
    "username": "wordpress",
    "password": "fixture",
    "database": "wordpress",
}

_value = partial(value, ROLE)
_rendered = partial(rendered, ROLE)
_tasks = partial(tasks, ROLE)


class TestMariadbCluster(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = _rendered(ENGINE, **FOUND)
        cls.running = {
            **cls.engine["StatefulSet", "mariadb"],
            "status": {"readyReplicas": 3},
        }
        (cls.config,) = [
            item["data"]["haproxy.cfg"]
            for (kind, _name), item in cls.engine.items()
            if kind == "ConfigMap" and "haproxy.cfg" in item["data"]
        ]
        (cls.container,) = cls.running["spec"]["template"]["spec"]["containers"]
        chosen = _value("{{ MARIADB_CLUSTER.storage_class }}")
        cls.servers = [
            *(server(name, "9.99") for name in "abc"),
            {"kind": "StorageClass", "metadata": {"name": chosen}},
        ]

    def _held(self, ready: int) -> list[dict[str, Any]]:
        """
        Args:
            ready: how many instances take connections.

        Returns:
            What runs, with an instance on each of the servers a, b and c.
        """
        marks = self.running["spec"]["template"]["metadata"]["labels"]
        pods = [
            {
                "kind": "Pod",
                "metadata": {"name": f"mariadb-{number}", "labels": marks},
                "spec": {"nodeName": name},
            }
            for number, name in enumerate("abc")
        ]
        workload = {**copy.deepcopy(self.running), "status": {"readyReplicas": ready}}
        return [workload, *pods]

    def _ingress(self, name: str) -> list[dict[str, Any]]:
        return self.engine["NetworkPolicy", name]["spec"]["ingress"]

    def _lacks(self, **given: Any) -> list[str]:
        """
        Args:
            given: what stands for facts and variables of the play.

        Returns:
            The reasons for which the deploy stops before its first change.
        """
        (known,) = [
            _trusted(task["vars"])
            for task in _tasks("03_kubernetes.yml")
            if "mariadb_cluster_lacks" in task.get("vars", {})
        ]
        facts = {**known, **FOUND, "engine_servers": self.servers, **given}
        return _value(known["mariadb_cluster_lacks"], **facts)

    def test_the_proxy_leads_to_the_one_instance_that_says_it_writes(self) -> None:
        hosts = re.findall(
            r"^ +server \S+ ([^.\s]+)\.\S+:(\d+) check port (\d+) ",
            self.config,
            re.MULTILINE,
        )
        self.assertEqual(self.running["spec"]["replicas"], len(hosts))
        door = {"matchLabels": {SERVICE_LABEL: PROXY}}
        (rule,) = [
            rule
            for rule in self._ingress("instances")
            if {"podSelector": door} in rule["from"]
        ]
        opened = {item["port"] for item in rule["ports"]}
        for host, port, asked in hosts:
            with self.subTest(host):
                spec = self.engine["Service", host]["spec"]
                self.assertEqual({int(port), int(asked)}, opened)
                self.assertLessEqual(opened, {item["port"] for item in spec["ports"]})

    def test_the_instances_find_each_other_without_a_name_service(self) -> None:
        env = {item["name"]: item.get("value") for item in self.container["env"]}
        names = env["ELECTOR_PEERS"].split(",")
        links = env["ELECTOR_PEER_ADDRESSES"].split()
        self.assertEqual(self.running["spec"]["replicas"], len(names))
        self.assertEqual(
            [f"$({name.upper().replace('-', '_')}_SERVICE_HOST)" for name in names],
            links,
        )
        for name in names:
            self.assertIn(("Service", name), self.engine)

    def test_an_instance_ends_a_copy_that_fell_silent(self) -> None:
        spec = importlib.util.spec_from_file_location("seed_relay", RELAY)
        relay = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(relay)
        env = {item["name"]: item.get("value", "") for item in self.container["env"]}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(
                _value("{{ MARIADB_CLUSTER.seed_silence_seconds }}"),
                relay.given_silence(),
            )

    def test_an_instance_may_say_that_it_is_empty_and_nothing_else(self) -> None:
        env = {item["name"]: item.get("value") for item in self.container["env"]}
        lease, peers = env["ELECTOR_LEASE"], env["ELECTOR_PEERS"].split(",")
        named = {
            name
            for rule in self.engine["Role", "mariadb"]["rules"]
            if "leases" in rule["resources"]
            for name in rule.get("resourceNames", ())
        }
        self.assertEqual({lease, *empty_notes(lease, len(peers))}, named)

    def test_the_cluster_asks_the_sign_the_election_leaves(self) -> None:
        asked = self.container["livenessProbe"]["exec"]["command"]
        env = {
            item["name"]: item["value"]
            for item in self.container["env"]
            if "value" in item
        }
        source = PROJECT_ROOT / "roles/sys-svc-engine/files/python"
        with tempfile.TemporaryDirectory() as folder:
            sign = Path(folder, Path(env["ELECTOR_PULSE_FILE"]).name)
            now = time.clock_gettime(time.CLOCK_BOOTTIME)
            for age, alive in ((None, True), (0, True), (60, False)):
                if age is not None:
                    sign.write_text(str(now - age))
                done = subprocess.run(
                    asked,
                    env={
                        "PATH": os.environ["PATH"],
                        "PYTHONPATH": str(source),
                        "ELECTOR_PULSE_FILE": str(sign),
                    },
                    timeout=30,
                    check=False,
                )
                with self.subTest(age=age):
                    self.assertIs(alive, done.returncode == 0)

    def test_the_pods_have_no_right_the_level_restricted_refuses(self) -> None:
        for (kind, name), item in self.engine.items():
            if kind not in ("StatefulSet", "DaemonSet"):
                continue
            pod = item["spec"]["template"]["spec"]
            with self.subTest(name):
                self.assertTrue(pod["securityContext"]["runAsNonRoot"])
                for container in pod["containers"]:
                    own = container["securityContext"]
                    self.assertTrue(own["readOnlyRootFilesystem"])
                    self.assertFalse(own["allowPrivilegeEscalation"])
                    self.assertEqual(["ALL"], own["capabilities"]["drop"])

    def test_the_proxy_answers_where_the_cluster_asks_whether_it_lives(self) -> None:
        pod = self.engine["DaemonSet", "proxy"]["spec"]["template"]["spec"]
        (container,) = pod["containers"]
        ready = container["readinessProbe"]["httpGet"]["port"]
        self.assertIn(f"bind :{ready}\n", self.config)

    def test_only_the_apps_with_a_mariadb_get_in(self) -> None:
        (rule,) = self._ingress("consumers")
        (source,) = rule["from"]
        (names,) = source["namespaceSelector"]["matchExpressions"]
        self.assertIn("web-app-wordpress", names["values"])
        self.assertNotIn("web-app-fider", names["values"])

    def test_the_administrator_asks_for_a_check_that_every_instance_has(self) -> None:
        (suffix,) = [
            word.partition("=")[2]
            for word in _value("{{ MARIADB_ADMIN_CALL }}")
            if word.startswith("--defaults-group-suffix=")
        ]
        (text,) = [
            text
            for (kind, _name), item in self.engine.items()
            for path, text in item.get("data", {}).items()
            if kind == "ConfigMap" and path.endswith(".cnf")
        ]
        settings = configparser.ConfigParser(allow_no_value=True)
        settings.read_string(text)
        self.assertTrue(settings[f"mariadb-client{suffix}"]["init-command"])

    def test_the_instances_ask_the_api_for_no_secret(self) -> None:
        rules = self.engine["Role", "mariadb"]["rules"]
        asked = {name for rule in rules for name in rule["resources"]}
        self.assertFalse(asked & {"secrets", "*"})

    def test_a_cluster_that_fits_is_taken(self) -> None:
        self.assertEqual([], self._lacks())
        self.assertEqual([], self._lacks(engine_held=[self.running]))

    def test_two_servers_are_too_few_for_the_first_deploy_only(self) -> None:
        two = [item for item in self.servers if item["metadata"]["name"] != "c"]
        self.assertEqual(1, len(self._lacks(engine_servers=two)))
        held = self._lacks(engine_servers=two, engine_held=[self.running])
        self.assertEqual([], held)

    def test_data_of_another_release_is_refused(self) -> None:
        held = {"engine_held": [self.running]}
        self.assertEqual(1, len(self._lacks(MARIADB_VERSION="99.1", **held)))

    def test_volumes_that_cannot_become_what_is_asked_are_refused(self) -> None:
        held = {"engine_held": [self.running]}
        cluster = _value("{{ MARIADB_CLUSTER }}")
        for change in (
            {"storage": "21GB"},
            {"storage_class": "other"},
            {"instances": 5},
        ):
            with self.subTest(change=change):
                given = {"MARIADB_CLUSTER": {**cluster, **change}, **held}
                self.assertTrue(self._lacks(**given))

    def test_the_backup_finds_every_instance_and_the_writer(self) -> None:
        spec, engine = self.running["spec"], ENGINES["mariadb"]
        (claim,) = spec["volumeClaimTemplates"]
        name = _value("{{ MARIADB_CLUSTER.name }}")
        self.assertEqual(Place(ROLE, "mariadb", name), operated_by(ROLE, claim))
        marks = spec["template"]["metadata"]["labels"]
        self.assertEqual(name, marks[engine.label])
        writer = self.engine["Service", f"{name}-rw"]["spec"]["selector"]
        self.assertLessEqual(engine.writer.items(), writer.items())
        containers = spec["template"]["spec"]["containers"]
        self.assertEqual([engine.container or name], [i["name"] for i in containers])

    def test_a_new_name_is_refused_while_another_engine_holds_the_data(self) -> None:
        older = {**self.running["metadata"], "name": "older"}
        found = self._lacks(engine_held=[{**self.running, "metadata": older}])
        self.assertEqual(1, len(found), found)

    def test_the_instances_keep_their_settings_while_a_server_is_lost(self) -> None:
        (task,) = [
            task for task in _tasks("03_kubernetes.yml") if "kubernetes_engine" in task
        ]
        for lost, kept in (([], False), (["c"], True)):
            given = {
                "engine_image_held": "engine:two",
                "mariadb_lost": lost,
                "engine_held": self._held(2),
            }
            with self.subTest(lost=lost):
                text = _value(task["kubernetes_engine"]["manifests"], **given)
                found = text if isinstance(text, dict) else json.loads(text)
                ((after,), _) = found["waves"]
                self.assertEqual(kept, self.running["spec"] == after["spec"])
                waiting = _value(WAITING, **given)
                self.assertEqual(kept, bool(waiting))
                kinds = _value(
                    task["kubernetes_engine"]["kept"], mariadb_waiting=waiting
                )
                self.assertEqual(kept, "ConfigMap" in kinds)

    def test_a_new_password_of_the_instances_restarts_none_of_them(self) -> None:
        newer = _rendered(ENGINE, **FOUND, MARIADB_REPLICATION_PWD="newer")
        name = _value("{{ MARIADB_CLUSTER.name | mariadb_logins_name }}")
        before, after = (found["Secret", name] for found in (self.engine, newer))
        self.assertNotEqual(before["data"], after["data"])
        self.assertEqual(
            self.engine["StatefulSet", "mariadb"], newer["StatefulSet", "mariadb"]
        )
        (asked,) = [
            [block["when"], task["when"]]
            for block in _tasks("03_kubernetes.yml")
            for task in block.get("block", [])
            if task.get("register") == "mariadb_logins_changed"
        ]
        notes = json.dumps(before["metadata"]["annotations"])
        self.assertIn(SETTINGS_MARK, notes)
        for variables, changes in (
            ({}, False),
            ({"MARIADB_REPLICATION_PWD": "x"}, True),
        ):
            with self.subTest(variables):
                given = {
                    "engine_held": [self.running],
                    "mariadb_logins_read": {"stdout": notes},
                    **variables,
                }
                holds = [_value(f"{{{{ {word} }}}}", **given) for word in asked]
                self.assertEqual(changes, all(holds))

    def test_only_a_new_password_closes_the_connections_of_an_app(self) -> None:
        (condition,) = [
            task["when"]
            for task in _tasks("04_kubernetes_consumer.yml")
            if task.get("register") == "mariadb_consumer_closed"
        ]
        name = _value("{{ app | mariadb_consumer_login }}", app=APP)
        self.assertIn(("Secret", name), _rendered(CONSUMER, app=APP))
        for app, closes in ((APP, False), ({**APP, "password": "newer"}, True)):
            with self.subTest(closes=closes):
                found = _value(
                    f"{{{{ {condition} }}}}",
                    MARIADB_CONSUMER=app,
                    mariadb_consumer_logins={"stdout_lines": [f"secret/{name}"]},
                )
                self.assertEqual(closes, found)

    def test_the_deploy_of_an_app_and_of_the_engine_own_different_objects(self) -> None:
        app = _rendered(CONSUMER, app=APP)
        self.assertFalse(app.keys() & self.engine.keys())
        for item in app.values():
            self.assertEqual(APP["application"], item["metadata"]["labels"][PART_LABEL])
        for item in self.engine.values():
            self.assertNotIn(PART_LABEL, item["metadata"].get("labels", {}))


if __name__ == "__main__":
    unittest.main()
