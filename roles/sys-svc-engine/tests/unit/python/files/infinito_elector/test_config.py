from __future__ import annotations

import contextlib
import io
import os
import unittest
import unittest.mock as mock

from infinito_elector_src import config as elector_config
from infinito_elector_src.config import address_of, build_note, parse_args
from infinito_elector_src.kubernetes import LeaseNote
from infinito_elector_src.lock import EtcdLeaseLock

COMMON = {
    "ELECTOR_ENGINE": "mariadb",
    "ELECTOR_HOST_ID": "m1",
    "ELECTOR_PEERS": "m1,m2",
    "ELECTOR_PEER_TEMPLATE": "mariadb-{host}",
    "ELECTOR_PORT": "8009",
}
ETCD = {
    "ELECTOR_ETCD_ENDPOINTS": "https://etcd-m1:2379",
    "ELECTOR_ETCD_USER": "mariadb-elector",
    "ELECTOR_ETCD_PASSWORD_FILE": "/run/secrets/etcd",
    "ELECTOR_KEY": "/infinito/mariadb/writer",
}
KUBERNETES = {
    "ELECTOR_LOCK": "kubernetes",
    "ELECTOR_API_SERVER": "https://kubernetes.default.svc",
    "ELECTOR_API_TOKEN_FILE": "/run/token",
    "ELECTOR_API_CA_FILE": "/run/ca.crt",
    "ELECTOR_NAMESPACE": "svc-db-mariadb",
    "ELECTOR_LEASE": "mariadb-writer",
    "ELECTOR_POD": "mariadb-0",
    "ELECTOR_POD_SELECTOR": "app=mariadb",
}
MARIADB = {
    "ELECTOR_MARIADB_DEFAULTS_FILE": "/etc/elector.cnf",
    "ELECTOR_MARIADB_SOCKET": "/run/mysqld/mysqld.sock",
    "ELECTOR_MARIADB_LOCAL_USER": "mysql",
    "ELECTOR_REPLICATION_USER": "replication",
    "ELECTOR_REPLICATION_PASSWORD_FILE": "/run/secrets/repl",
}
OPENLDAP = {
    "ELECTOR_LDAP_DATABASE_DN": "olcDatabase={1}mdb,cn=config",
    "ELECTOR_LDAP_SUFFIX": "dc=example,dc=test",
    "ELECTOR_LDAP_BIND_DN": "cn=admin,dc=example,dc=test",
    "ELECTOR_LDAP_BIND_PASSWORD_FILE": "/run/slapd/pw",
}


def _parse(env):
    with mock.patch.dict(os.environ, env, clear=True):
        return parse_args([])


def _rejected(env) -> bool:
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            _parse(env)
    except SystemExit:
        return True
    return False


class TestBuildNote(unittest.TestCase):
    def setUp(self) -> None:
        for name in ("read_secret", "http_transport", "api_transport"):
            patcher = mock.patch.object(elector_config, name, return_value="fixture")
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_note_is_in_the_store_of_the_lock(self) -> None:
        for env, wanted in ((ETCD, EtcdLeaseLock), (KUBERNETES, LeaseNote)):
            with self.subTest(wanted=wanted.__name__):
                args = _parse({**COMMON, **env, **MARIADB})
                self.assertIs(type(build_note(args, "m2")), wanted)


class TestParseArgs(unittest.TestCase):
    def test_mariadb_reads_every_option_from_env(self) -> None:
        args = _parse({**COMMON, **ETCD, **MARIADB})
        self.assertEqual(args.etcd_endpoints, "https://etcd-m1:2379")
        self.assertEqual(args.port, 8009)
        self.assertEqual(args.key, "/infinito/mariadb/writer")
        self.assertEqual(args.mariadb_socket, "/run/mysqld/mysqld.sock")

    def test_openldap_reads_every_option_from_env(self) -> None:
        args = _parse({**COMMON, **ETCD, **OPENLDAP, "ELECTOR_ENGINE": "openldap"})
        self.assertEqual(args.ldap_database_dn, "olcDatabase={1}mdb,cn=config")

    def test_every_deployment_setting_is_required(self) -> None:
        for name in (*COMMON, *ETCD, *MARIADB):
            with self.subTest(missing=name):
                env = {**COMMON, **ETCD, **MARIADB}
                del env[name]
                self.assertTrue(_rejected(env))

    def test_a_host_id_leads_to_the_address_in_its_place(self) -> None:
        env = {**COMMON, **ETCD, **MARIADB}
        del env["ELECTOR_PEER_TEMPLATE"]
        find = address_of(
            _parse({**env, "ELECTOR_PEER_ADDRESSES": "10.43.0.7 fd00::8"})
        )
        self.assertEqual(["10.43.0.7", "fd00::8"], [find("m1"), find("m2")])

    def test_only_an_address_for_each_instance_is_taken(self) -> None:
        env = {**COMMON, **ETCD, **MARIADB}
        for given in (
            "10.43.0.7",
            "10.43.0.7 10.43.0.8 10.43.0.9",
            "10.43.0.7 $(MARIADB_1_SERVICE_HOST)",
            "10.43.0.7 --init-command=DROP",
        ):
            with self.subTest(given=given):
                self.assertTrue(_rejected({**env, "ELECTOR_PEER_ADDRESSES": given}))

    def test_a_seed_port_needs_the_seed_relay(self) -> None:
        env = {**COMMON, **ETCD, **MARIADB, "ELECTOR_SEED_PORT": "4444"}
        self.assertTrue(_rejected(env))
        relay = "/opt/db-elector/seed_relay.py"
        args = _parse({**env, "ELECTOR_SEED_RELAY": relay})
        self.assertEqual(args.seed_relay, relay)

    def test_openldap_settings_are_required_for_openldap(self) -> None:
        for name in OPENLDAP:
            with self.subTest(missing=name):
                env = {**COMMON, **ETCD, **OPENLDAP, "ELECTOR_ENGINE": "openldap"}
                del env[name]
                self.assertTrue(_rejected(env))

    def test_the_lock_is_etcd_unless_another_one_is_named(self) -> None:
        self.assertEqual("etcd", _parse({**COMMON, **ETCD, **MARIADB}).lock)
        self.assertTrue(_rejected({**COMMON, **MARIADB}))
        self.assertTrue(
            _rejected({**COMMON, **ETCD, **MARIADB, "ELECTOR_LOCK": "zookeeper"})
        )

    def test_kubernetes_needs_its_own_options_and_none_of_etcd(self) -> None:
        args = _parse({**COMMON, **KUBERNETES, **MARIADB})
        self.assertIsNone(args.etcd_endpoints)
        for name in KUBERNETES:
            with self.subTest(missing=name):
                env = {**COMMON, **KUBERNETES, **MARIADB}
                del env[name]
                self.assertTrue(_rejected(env))


if __name__ == "__main__":
    unittest.main()
