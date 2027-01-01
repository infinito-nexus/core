import argparse
import itertools
import unittest
import unittest.mock as mock

from infinito_elector_src import __main__ as elector_main
from infinito_elector_src import config as elector_config
from infinito_elector_src import mariadb_seed
from infinito_elector_src.elector import Elector
from infinito_elector_src.kubernetes import KubernetesLeaseLock, WriterLabel
from infinito_elector_src.lock import EtcdLeaseLock, LockError
from infinito_elector_src.mariadb import MariaDBRole
from infinito_elector_src.mariadb_sealed import SealedMariaDBRole
from infinito_elector_src.sealed import SealedElector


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


ETCD = {
    "lock": "etcd",
    "etcd_endpoints": "https://e1:2379, https://e2:2379",
    "etcd_ca_file": None,
    "etcd_user": "elector",
    "etcd_password_file": "/run/secrets/etcd",
    "key": "/infinito/mariadb/writer",
}
KUBERNETES = {
    "lock": "kubernetes",
    "api_server": "https://kubernetes.default.svc",
    "api_token_file": "/run/token",
    "api_ca_file": "/run/ca.crt",
    "namespace": "svc-db-mariadb",
    "lease": "mariadb-writer",
    "pod": "mariadb-0",
    "pod_selector": "app=mariadb",
}
MARIADB = {
    "peers": "m1,m2,m3",
    "peer_template": "{host}.db",
    "peer_addresses": None,
    "mariadb_defaults_file": "/run/secrets/elector.cnf",
    "replication_user": "replication",
}


class TestBuildElector(unittest.TestCase):
    def setUp(self):
        for module, name in (
            (elector_config, "read_secret"),
            (elector_config, "http_transport"),
            (elector_config, "api_transport"),
        ):
            patcher = mock.patch.object(module, name, return_value="fixture")
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_with_etcd_the_election_stays_as_it_is(self):
        elector = elector_main.build_elector(_args(**ETCD, **MARIADB, engine_pid=None))
        self.assertIs(type(elector), Elector)
        self.assertNotIsInstance(elector.role, SealedMariaDBRole)

    def test_with_a_lease_no_received_write_is_given_up(self):
        elector = elector_main.build_elector(
            _args(**KUBERNETES, **MARIADB, engine_pid=42)
        )
        self.assertIsInstance(elector, SealedElector)
        self.assertIsInstance(elector.role, SealedMariaDBRole)

    def test_the_fence_ends_the_process_of_the_engine(self):
        elector = elector_main.build_elector(
            _args(**KUBERNETES, **MARIADB, engine_pid=42)
        )
        with mock.patch("os.kill") as kill:
            elector.end()
        self.assertEqual(kill.call_args.args[0], 42)

    def test_without_the_process_there_is_no_election(self):
        with self.assertRaises(SystemExit):
            elector_main.build_elector(_args(**KUBERNETES, **MARIADB, engine_pid=None))


class TestBuildDonor(unittest.TestCase):
    def test_openldap_has_no_seed_handler(self):
        self.assertIsNone(
            elector_main.build_donor(_args(engine="openldap"), role=object())
        )

    def test_mariadb_without_a_seed_port_has_no_seed_handler(self):
        self.assertIsNone(
            elector_main.build_donor(_args(seed_port=None), role=object())
        )

    def test_mariadb_with_a_seed_port_serves_seed_requests(self):
        handler = elector_main.build_donor(_args(), role=object())
        self.assertTrue(callable(handler))
        self.assertEqual(handler.__name__, "handle")

    def test_only_a_role_that_is_not_sealed_pauses_for_its_copy(self):
        for role, pausing in ((MariaDBRole, True), (SealedMariaDBRole, False)):
            with (
                self.subTest(role=role.__name__),
                mock.patch.object(mariadb_seed, "Donor") as donor,
            ):
                elector_main.build_donor(_args(), role=mock.Mock(spec=role))
                self.assertIs(pausing, donor.call_args.kwargs["pausing"])


class SilentCluster:
    """An API server that gives no answer after a moment, in simulated time.

    Args:
        silent_from: the moment.
        takes: the seconds an answer takes before it.
    """

    def __init__(self, silent_from, takes):
        self.silent_from, self.takes = silent_from, takes
        self.now = self.contact = 0.0
        self.versions = itertools.count()
        self.closed = []

    def close(self):
        self.closed.append(self.now)

    def __call__(self, *_files, timeout=2.0):
        def call(_method, path, body):
            if self.now > self.silent_from:
                self.now += timeout
                raise LockError("no answer")
            self.contact = self.now
            self.now += self.takes
            if "leases" not in path:
                return 200, {}
            if body is None:
                return 404, {}
            body["metadata"]["resourceVersion"] = str(next(self.versions))
            return 200, body

        return call


class TestDeadline(unittest.TestCase):
    def test_a_writer_that_asks_etcd_keeps_the_whole_deadline(self):
        with (
            mock.patch.object(elector_config, "read_secret", return_value="fixture"),
            mock.patch.object(elector_config, "http_transport"),
            mock.patch.object(elector_config, "api_transport"),
            mock.patch.object(elector_main, "build_role"),
        ):
            deadlines = [
                elector_main.build_elector(_args(**given)).renew_deadline
                for given in (ETCD, KUBERNETES)
            ]
        self.assertEqual(elector_main.RENEW_DEADLINE_SECONDS, deadlines[0])
        self.assertLess(deadlines[1], deadlines[0])

    def test_a_writer_the_cluster_does_not_hear_closes_within_ten_seconds(self):
        for start, takes in itertools.product((20.0, 20.9, 21.7), (0.01, 0.9)):
            cluster = SilentCluster(start, takes)
            role = mock.Mock(**{"rank.return_value": 1, "quorum.return_value": 1})
            role.peer_ranks.return_value = {}
            with (
                self.subTest(start=start, takes=takes),
                mock.patch.object(elector_config, "api_transport", cluster),
                mock.patch.object(elector_main, "build_role", return_value=role),
            ):
                elector = elector_main.build_elector(_args(**KUBERNETES))
                elector.clock = elector.lock._clock = lambda at=cluster: at.now
                elector.tick()
                self.assertTrue(elector.holding)
                role.become_read_only.side_effect = cluster.close
                while not cluster.closed:
                    cluster.now += elector.retry_seconds
                    elector.tick()
                self.assertLessEqual(cluster.closed[0] - cluster.contact, 10)
                self.assertGreater(cluster.closed[0] - cluster.contact, 5)


class TestBuildCoordination(unittest.TestCase):
    def test_etcd_brings_no_endpoint(self):
        args = _args(**ETCD)
        with (
            mock.patch.object(elector_config, "read_secret", return_value="fixture"),
            mock.patch.object(elector_config, "http_transport") as transport,
        ):
            lock, endpoint = elector_main.build_coordination(args)
        self.assertIsInstance(lock, EtcdLeaseLock)
        self.assertIsNone(endpoint)
        self.assertEqual(
            transport.call_args.args[0], ["https://e1:2379", "https://e2:2379"]
        )

    def test_kubernetes_brings_the_writer_label(self):
        args = _args(**KUBERNETES)
        with mock.patch.object(elector_config, "api_transport"):
            lock, endpoint = elector_main.build_coordination(args)
        self.assertIsInstance(lock, KubernetesLeaseLock)
        self.assertIsInstance(endpoint, WriterLabel)


if __name__ == "__main__":
    unittest.main()
