import argparse
import unittest
import unittest.mock as mock

from infinito_elector_src import __main__ as elector_main
from infinito_elector_src import config as elector_config
from infinito_elector_src.__main__ import build_coordination, build_donor
from infinito_elector_src.kubernetes import KubernetesLeaseLock, WriterLabel
from infinito_elector_src.lock import EtcdLeaseLock


def _args(**overrides):
    values = {
        "engine": "mariadb",
        "host_id": "m1",
        "seed_port": 4444,
        "seed_relay": "relay:4445",
        "replication_password_file": "/run/secrets/repl",
        "mariadb_local_user": "mysql",
        "mariadb_socket": "/run/mysqld/mysqld.sock",
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class TestBuildDonor(unittest.TestCase):
    def test_openldap_has_no_seed_handler(self):
        self.assertIsNone(build_donor(_args(engine="openldap"), role=object()))

    def test_mariadb_without_a_seed_port_has_no_seed_handler(self):
        self.assertIsNone(build_donor(_args(seed_port=None), role=object()))

    def test_mariadb_with_a_seed_port_serves_seed_requests(self):
        handler = build_donor(_args(), role=object())
        self.assertTrue(callable(handler))
        self.assertEqual(handler.__name__, "handle")


class TestBuildCoordination(unittest.TestCase):
    def test_etcd_brings_no_endpoint(self):
        args = _args(
            lock="etcd",
            etcd_endpoints="https://e1:2379, https://e2:2379",
            etcd_ca_file=None,
            etcd_user="elector",
            etcd_password_file="/run/secrets/etcd",
            key="/writer",
        )
        with (
            mock.patch.object(elector_config, "read_secret", return_value="fixture"),
            mock.patch.object(elector_config, "http_transport") as transport,
        ):
            lock, endpoint = build_coordination(args)
        self.assertIsInstance(lock, EtcdLeaseLock)
        self.assertIsNone(endpoint)
        self.assertEqual(
            transport.call_args.args[0], ["https://e1:2379", "https://e2:2379"]
        )

    def test_kubernetes_brings_the_writer_label(self):
        args = _args(
            lock="kubernetes",
            api_server="https://kubernetes.default.svc",
            api_token_file="/run/token",
            api_ca_file="/run/ca.crt",
            namespace="svc-db-mariadb",
            lease="mariadb-writer",
            pod="mariadb-0",
            pod_selector="app=mariadb",
        )
        with mock.patch.object(elector_main, "api_transport"):
            lock, endpoint = build_coordination(args)
        self.assertIsInstance(lock, KubernetesLeaseLock)
        self.assertIsInstance(endpoint, WriterLabel)


if __name__ == "__main__":
    unittest.main()
