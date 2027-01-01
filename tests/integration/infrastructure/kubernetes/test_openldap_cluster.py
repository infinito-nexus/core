# covers: roles/svc-db-openldap/** roles/sys-svc-compose/templates/kubernetes/** roles/sys-svc-compose/meta/services.yml plugins/lookup/network_consumers.py utils/roles/db/openldap_cluster.py utils/roles/db/cluster/** utils/roles/openldap_ha.py
"""What the deploy hands to the cluster for the central OpenLDAP."""

from __future__ import annotations

import base64
import contextlib
import copy
import re
import select
import socket
import threading
import time
import unittest
from functools import partial
from typing import Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.db.openldap_cluster import (
    DirectoryError,
    first_directory,
    held_directories,
    lost_directory,
)
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._engine import rendered, tasks, value
from ._render import _trusted

ROLE = "svc-db-openldap"
IMAGE = "images.infinito.internal/svc-db-openldap/openldap_custom:13.8-slim-1"
OLDER = "images.infinito.internal/svc-db-openldap/openldap_custom:12.9-slim-1"
FIRST, SECOND = "a" * 16, "b" * 16
ASKED = (
    "OPENLDAP_CLUSTER_SETTINGS | combine("
    "{'held': held, 'lost': lost, 'image': image, 'directory': directory})"
)
PACKET_BYTES, SLOW_BYTES, SLOW_PAUSE = 1398, 4096, 0.08
MANIFESTS = f"{{{{ application_id | openldap_engine_manifests({ASKED}) }}}}"
WAITING = f"{{{{ application_id | openldap_held_back({ASKED}) }}}}"
ANEW = f"{{{{ application_id | openldap_starts_anew({ASKED}) }}}}"


FOUND = {"held": [], "lost": [], "image": IMAGE, "directory": FIRST}

_value = partial(value, ROLE, **FOUND)
_objects = partial(rendered, ROLE, MANIFESTS, **FOUND)


def _secrets(objects: dict[tuple[str, str], dict[str, Any]]) -> dict[str, str]:
    return {
        key: base64.b64decode(text).decode()
        for (kind, _name), item in objects.items()
        if kind == "Secret"
        for key, text in item["data"].items()
    }


def _task(word: str) -> dict[str, Any]:
    (found,) = [
        _trusted(task["vars"])
        for task in tasks(ROLE, "09_kubernetes.yml")
        if word in (task.get("vars") or {})
    ]
    return found


def _longest_pause(sends: int, receives: int, seconds: float) -> float:
    """
    Args:
        sends: the buffer of the sending side in bytes.
        receives: the one of the receiving side.
        seconds: how long to look.

    Returns:
        How many seconds the sending side saw no progress at most, with packets
        as small as those between two servers.
    """
    with socket.create_server(("127.0.0.1", 0)) as door:
        door.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, PACKET_BYTES)
        taker = socket.socket()
        taker.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, PACKET_BYTES)
        taker.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, receives // 2)
        taker.connect(door.getsockname())
        giver, _ = door.accept()
    giver.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, sends)
    giver.setblocking(False)
    is_over = threading.Event()

    def take() -> None:
        while not is_over.is_set():
            taker.recv(SLOW_BYTES)
            time.sleep(SLOW_PAUSE)

    slow = threading.Thread(target=take)
    slow.start()
    longest, ends = 0.0, time.monotonic() + seconds
    with taker, giver:
        while (began := time.monotonic()) < ends:
            select.select([], [giver], [], seconds)
            longest = max(longest, time.monotonic() - began)
            with contextlib.suppress(BlockingIOError):
                giver.send(b"x" * SLOW_BYTES)
        is_over.set()
        slow.join()
    return longest


class TestOpenldapCluster(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.objects = _objects()
        cls.workload = cls.objects["StatefulSet", "openldap"]
        cls.pod = cls.workload["spec"]["template"]["spec"]
        (cls.container,) = cls.pod["containers"]
        cls.env = {item["name"]: item.get("value") for item in cls.container["env"]}

    def _running(self, ready: int = 3) -> list[dict[str, Any]]:
        workload = {**copy.deepcopy(self.workload), "status": {"readyReplicas": ready}}
        marks = self.workload["spec"]["template"]["metadata"]["labels"]
        pods = [
            {
                "kind": "Pod",
                "metadata": {"name": f"openldap-{number}", "labels": marks},
                "spec": {"nodeName": f"s{number}"},
            }
            for number in range(3)
        ]
        return [workload, *pods]

    def test_a_deploy_hands_on_the_directory_a_restore_put_there(self) -> None:
        held = self._running()
        for item in held[0]["spec"]["template"]["spec"]["containers"][0]["env"]:
            if item["name"] == "GENERATION":
                item["value"] = SECOND
        read = "{{ held | openldap_directory_of('openldap') }}"
        self.assertEqual(SECOND, _value(read, held=held))
        self.assertEqual("", _value(read, held=[]))

    def test_the_first_directory_is_made_only_where_every_instance_is_empty(
        self,
    ) -> None:
        self.assertEqual("", first_directory(3, [[], [], []]))
        self.assertEqual(FIRST, first_directory(3, [[], [FIRST], [FIRST]]))
        for held in ([[], []], [[FIRST], [SECOND], []]):
            with self.subTest(held=held), self.assertRaises(DirectoryError):
                first_directory(3, held)

    def test_a_directory_is_lost_only_when_every_instance_says_so(self) -> None:
        self.assertTrue(lost_directory(FIRST, 3, [[], [], [SECOND]]))
        self.assertFalse(lost_directory(FIRST, 3, [[], []]))
        self.assertFalse(lost_directory(FIRST, 3, [[], [FIRST], []]))
        self.assertFalse(lost_directory("", 3, [[], [], []]))

    def test_half_an_answer_of_an_instance_counts_as_none(self) -> None:
        self.assertEqual([[FIRST], []], held_directories([f"{FIRST}\nend\n", "end\n"]))
        for answer in ("", FIRST, "../x\nend"):
            with self.subTest(answer=answer), self.assertRaises(DirectoryError):
                held_directories([answer])

    def test_the_proxy_leads_to_the_one_instance_that_says_it_writes(self) -> None:
        (config,) = [
            item["data"]["haproxy.cfg"]
            for (kind, _name), item in self.objects.items()
            if kind == "ConfigMap" and "haproxy.cfg" in item["data"]
        ]
        hosts = re.findall(
            r"^ +server \S+ ([^.\s]+)\.\S+:(\d+) check port (\d+) ",
            config,
            re.MULTILINE,
        )
        self.assertEqual(self.workload["spec"]["replicas"], len(hosts))
        for number, (host, port, asked) in enumerate(hosts):
            with self.subTest(host):
                spec = self.objects["Service", host]["spec"]
                self.assertEqual(
                    {int(port), int(asked)}, {item["port"] for item in spec["ports"]}
                )
                self.assertEqual(self.env["INSTANCE_PORT"], port)
                self.assertEqual(self.env["ELECTOR_PORT"], asked)
                self.assertEqual(
                    f"$({host.upper().replace('-', '_')}_SERVICE_HOST)",
                    self.env["INSTANCES"].split()[number],
                )

    def test_no_password_stands_in_a_pod_or_in_a_file_everybody_may_read(self) -> None:
        secrets = _secrets(self.objects)
        shown = str(
            [item for (kind, _name), item in self.objects.items() if kind != "Secret"]
        )
        for name in ("root_password", "replica_password"):
            self.assertGreater(len(secrets[name]), 20)
            self.assertNotIn(secrets[name], shown)
            for number in range(3):
                self.assertNotIn(secrets[name], secrets[f"openldap-{number}.ldif"])

    def test_the_account_of_the_instances_reaches_one_lease_and_no_secret(self) -> None:
        rules = self.objects["Role", "openldap"]["rules"]
        self.assertNotIn("secrets", str(rules))
        for rule in rules:
            if "leases" in rule["resources"] and rule["verbs"] != ["create"]:
                self.assertEqual([self.env["ELECTOR_LEASE"]], rule["resourceNames"])
            if "pods" in rule["resources"] and rule["verbs"] != ["list"]:
                names = [f"openldap-{number}" for number in range(3)]
                self.assertEqual(names, rule["resourceNames"])
        self.assertEqual("openldap", self.pod["serviceAccountName"])

    def test_the_pods_have_no_right_the_level_restricted_refuses(self) -> None:
        for (kind, name), item in self.objects.items():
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

    def test_the_owner_of_the_settings_is_the_user_the_pod_runs_as(self) -> None:
        own = self.pod["securityContext"]
        login = (
            f"gidNumber={own['runAsGroup']}+uidNumber={own['runAsUser']},"
            "cn=peercred,cn=external,cn=auth"
        )
        for number in range(3):
            text = _secrets(self.objects)[f"openldap-{number}.ldif"]
            self.assertIn(f'to * by dn.exact="{login}" manage by * none', text)

    def test_no_instance_waits_without_limit_for_a_lost_connection(self) -> None:
        services = load_yaml_any(
            str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES)
        )
        cluster = services["openldap"]["cluster"]
        wanted = {
            f"olcWriteTimeout: {cluster['send_seconds']}",
            f"olcTCPBuffer: write={cluster['send_buffer']}",
        }
        for number in range(3):
            text = _secrets(self.objects)[f"openldap-{number}.ldif"]
            whole_server, *_ = text.split("\n\n")
            with self.subTest(number=number):
                self.assertLessEqual(wanted, {*whole_server.splitlines()})

    def test_an_instance_that_copies_slowly_is_seen_to_go_on(self) -> None:
        services = load_yaml_any(
            str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES)
        )
        cluster = services["openldap"]["cluster"]
        own = {
            item["name"]: item["value"]
            for item in self.pod["securityContext"].get("sysctls", ())
        }
        kernel = read_text("/proc/sys/net/ipv4/tcp_rmem")
        *_, receives = map(int, own.get("net.ipv4.tcp_rmem", kernel).split())
        limit = cluster["send_seconds"]
        longest = _longest_pause(cluster["send_buffer"], receives, 4 * limit)
        self.assertLess(longest, limit)

    def test_only_the_apps_with_a_directory_get_in(self) -> None:
        (rule,) = self.objects["NetworkPolicy", "consumers"]["spec"]["ingress"]
        (source,) = rule["from"]
        (names,) = source["namespaceSelector"]["matchExpressions"]
        self.assertIn("web-app-phpldapadmin", names["values"])
        self.assertNotIn("svc-db-redis", names["values"])
        self.assertEqual([389], [item["port"] for item in rule["ports"]])

    def test_a_second_deploy_hands_over_the_same(self) -> None:
        self.assertEqual(self.objects, _objects(held=self._running()))

    def test_a_deploy_goes_on_with_what_runs_while_a_server_is_lost(self) -> None:
        given = {"held": self._running(ready=2), "lost": ["s2"], "image": f"{IMAGE}2"}
        self.assertEqual(1, len(_value(WAITING, **given)))
        self.assertEqual(
            self.workload["spec"], _objects(**given)["StatefulSet", "openldap"]["spec"]
        )
        given["lost"] = []
        self.assertEqual([], _value(WAITING, **given))
        self.assertNotEqual(
            self.workload["spec"], _objects(**given)["StatefulSet", "openldap"]["spec"]
        )

    def test_the_instances_end_together_once_their_own_password_changes(self) -> None:
        held = self._running()
        self.assertFalse(_value(ANEW))
        self.assertFalse(_value(ANEW, held=held))
        self.assertFalse(_value(ANEW, held=held, OPENLDAP_BIND_PW="new"))
        self.assertTrue(_value(ANEW, held=held, OPENLDAP_HA_ETCD_PASSWORD="new"))

    def test_a_new_password_of_the_apps_starts_the_pods_anew(self) -> None:
        later = _objects(OPENLDAP_BIND_PW="new")["StatefulSet", "openldap"]
        self.assertNotEqual(self.workload["spec"], later["spec"])

    def test_what_the_cluster_lacks_is_named_before_the_first_change(self) -> None:
        given = _task("openldap_cluster_lacks")
        servers = [
            {
                "kind": "Node",
                "metadata": {"name": name},
                "spec": {},
                "status": {"conditions": [{"type": "Ready", "status": "True"}]},
            }
            for name in "abc"
        ]
        local = {"kind": "StorageClass", "metadata": {"name": "local-path"}}
        older = self._running()
        older[0]["spec"]["template"]["spec"]["containers"][0]["image"] = OLDER
        larger = {**_value("{{ OPENLDAP_CLUSTER }}"), "storage": "3GB"}
        for name, lacks, more in (
            ("all is there", 0, {}),
            ("all runs", 0, {"openldap_held": self._running()}),
            ("two servers", 1, {"engine_servers": [*servers[:2], local]}),
            ("no storage class", 1, {"engine_servers": servers}),
            ("data of an older release", 1, {"openldap_held": older}),
            (
                "another size",
                1,
                {"openldap_held": self._running(), "OPENLDAP_CLUSTER": larger},
            ),
        ):
            with self.subTest(name):
                known = {
                    "engine_servers": [*servers, local],
                    "openldap_held": [],
                    **more,
                }
                found = _value(given["openldap_cluster_lacks"], **{**given, **known})
                self.assertEqual(lacks, len(found), found)


if __name__ == "__main__":
    unittest.main()
