# covers: utils/roles/db/faults/openldap.py utils/roles/db/faults/own.py utils/roles/db/faults/clients.py roles/svc-db-openldap/tests/e2e/cli/kubernetes/**
from __future__ import annotations

import base64
import unittest
import unittest.mock as mock
from types import SimpleNamespace
from typing import Any

from utils.kubernetes.model import SERVICE_LABEL
from utils.roles.db.faults.clients import connection
from utils.roles.db.faults.cluster import Cluster, RoundError
from utils.roles.db.faults.openldap import LdapCluster
from utils.roles.db.openldap_cluster import ROOT_FILE, SECRETS
from utils.roles.openldap_ha import render_cn_config

SETTINGS = render_cn_config(
    host_id="0",
    host_ids=["0", "1", "2"],
    peer_template="ldap://openldap-{host}:1389",
    suffix="dc=example,dc=org",
    root_dn="cn=administrator,dc=example,dc=org",
    schemas=[],
    uid_max_length=32,
    editor_group_dns=[],
    replica_dn="cn=0123456789abcdef,cn=replication",
)


def _pod(name: str, node: str) -> dict[str, Any]:
    return {
        "metadata": {"name": name, "labels": {SERVICE_LABEL: "openldap"}},
        "spec": {"nodeName": node},
    }


class TestLdapCluster(unittest.TestCase):
    def setUp(self) -> None:
        self.cluster = LdapCluster(
            "kubectl", {"s1": "one"}, "svc-db-openldap", "openldap", "openldap"
        )

    def test_a_lost_server_keeps_no_writer(self) -> None:
        pods = [_pod("openldap-0", "s0"), _pod("openldap-1", "s1")]
        with mock.patch.object(self.cluster, "own", return_value={"items": pods}):
            self.assertEqual(("openldap-0", "s0"), self.cluster.writer())
            self.cluster.lost.add("s0")
            self.assertEqual(("openldap-1", "s1"), self.cluster.writer())
            self.cluster.lost.add("s1")
            with self.assertRaises(RoundError):
                self.cluster.writer()

    def test_a_pod_that_only_looks_ready_is_a_gap(self) -> None:
        ask = {"exec": {"command": ["ready.sh"]}}
        pods = [_pod("openldap-0", "s0"), _pod("proxy-x", "s1")]
        pods[0]["spec"]["containers"] = [{"name": "openldap", "readinessProbe": ask}]
        pods[1]["spec"]["containers"] = [{"name": "proxy", "readinessProbe": {}}]
        for silent in ("", "openldap-0", "proxy-x"):

            def answer(place: list[str], *command: str, silent: str = silent) -> str:
                if place[0] == silent:
                    raise RoundError("container not found")
                return ""

            with (
                self.subTest(silent=silent),
                mock.patch.object(Cluster, "gaps", return_value=[]),
                mock.patch.object(self.cluster, "own", return_value={"items": pods}),
                mock.patch.object(self.cluster, "run_in", side_effect=answer) as asked,
            ):
                expected = [f"{silent} is not ready"] if silent else []
                self.assertEqual(expected, self.cluster.gaps())
                self.assertEqual(
                    [
                        mock.call(["openldap-0", "--container=openldap"], "ready.sh"),
                        mock.call(["proxy-x", "--container=proxy"], "true"),
                    ],
                    asked.call_args_list,
                )

    def test_the_clients_sign_in_as_the_apps_do(self) -> None:
        files = {ROOT_FILE: "hunter-word", "openldap-0.ldif": SETTINGS}
        coded = {
            name: base64.b64encode(text.encode()).decode()
            for name, text in files.items()
        }
        volume = {"name": SECRETS, "secret": {"secretName": "secrets-1"}}
        state = {"spec": {"template": {"spec": {"volumes": [volume]}}}}
        with (
            mock.patch.object(self.cluster, "state", return_value=state),
            mock.patch.object(self.cluster, "own", return_value={"data": coded}),
        ):
            login = self.cluster.login("web-app-a")
            place = self.cluster.database("web-app-a")
        self.assertEqual(
            {
                "HOST=host",
                "PORT=389",
                "USER=cn=administrator,dc=example,dc=org",
                "PASSWORD=hunter-word",
                "BASE_DN=dc=example,dc=org",
            },
            {
                line.replace("'", "")
                for line in connection(
                    "host", 389, login, place, self.cluster.PLACE
                ).splitlines()
            },
        )

    def test_past_the_proxy_a_client_reaches_the_port_of_the_instance(self) -> None:
        named = [{"name": "instance", "port": 1389}, {"name": "writer", "port": 8009}]
        with (
            mock.patch.object(self.cluster, "writer", return_value=("openldap-2", "s")),
            mock.patch.object(
                self.cluster, "own", return_value={"spec": {"ports": named}}
            ) as asked,
        ):
            self.assertEqual(("openldap-2", 1389), self.cluster.direct(389))
        asked.assert_called_once_with("service", "openldap-2")

    def test_a_write_is_deleted_at_the_writer(self) -> None:
        run = SimpleNamespace(run_id="round-1-writer", acks={1: 0, 2: 0, 3: 0})
        with (
            mock.patch.object(self.cluster, "writer", return_value=("openldap-2", "s")),
            mock.patch.object(self.cluster, "run_in") as asked,
        ):
            self.assertEqual(2, self.cluster.drop_write("dc=example,dc=org", run))
        place, *command = asked.call_args.args
        self.assertEqual("openldap-2", place[0])
        self.assertEqual(
            "cn=round-1-writer-2,ou=failover-check,dc=example,dc=org", command[-1]
        )


if __name__ == "__main__":
    unittest.main()
