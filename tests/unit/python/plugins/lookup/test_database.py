# covers: ansible.cfg meta/categories.yml plugins/lookup/database.py roles/** utils/annotations/__init__.py utils/annotations/message.py utils/cache/__init__.py utils/cache/base.py utils/cache/errors.py utils/cache/files.py utils/cache/gitignore.py utils/cache/yaml.py utils/manager/__init__.py utils/manager/credential_key.py utils/manager/value_generator.py utils/paths.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/config.py utils/roles/applications/services/__init__.py utils/roles/applications/services/database.py utils/roles/categories.py utils/roles/custom.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py utils/roles/pod.py utils/kubernetes/model.py utils/templating/__init__.py utils/templating/ansible.py utils/templating/expr.py
import importlib.util
import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from utils import openbao_client

from . import PROJECT_ROOT


def _load_module(rel_path: str, name: str):
    path = PROJECT_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class _DummyTemplar:
    def __init__(self, available_variables):
        self.available_variables = available_variables


class DatabaseLookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_lookup_mod = _load_module(
            "plugins/lookup/database.py", "lookup_database"
        )

    def _make_lookup(self, available_vars: dict):
        lm = self.db_lookup_mod.LookupModule()
        lm._templar = _DummyTemplar(available_vars)
        lm._loader = mock.MagicMock()
        patcher = mock.patch.object(self.db_lookup_mod, "lookup_loader")
        loader_mock = patcher.start()
        self.addCleanup(patcher.stop)
        loader_mock.get.return_value = mock.MagicMock(
            run=lambda _terms, variables=None, **_k: [
                (variables or {}).get("applications", {})
            ]
        )
        return lm

    @staticmethod
    def _fake_entity_name(role_name: str) -> str:
        """
        Make entity resolution deterministic for unit tests (no filesystem access).
        Mirrors the typical behavior for your role naming.
        """
        role_name = role_name.strip()
        for prefix in ("web-app-", "web-svc-", "svc-db-", "svc-", "persona-"):
            if role_name.startswith(prefix):
                return role_name[len(prefix) :]
        return role_name

    def test_invalid_terms_raises(self):
        vars_ = {"applications": {}, "ports": {}, "DIR_COMPOSITIONS": "/opt/compose/"}
        lookup = self._make_lookup(vars_)

        with self.assertRaises(AnsibleError):
            lookup.run([], variables=vars_)

        with self.assertRaises(AnsibleError):
            lookup.run(["a", "b", "c"], variables=vars_)

    def test_kwarg_want_is_not_supported_raises(self):
        vars_ = {"applications": {}, "ports": {}, "DIR_COMPOSITIONS": "/opt/compose/"}
        lookup = self._make_lookup(vars_)

        with self.assertRaises(AnsibleError):
            lookup.run(["web-app-foo"], variables=vars_, want="url_full")

    def test_no_dbtype_configured_returns_empty_like_vars_logic(self):
        applications = {
            "web-app-foo": {
                "services": {},
                "secrets": {"credentials": {"database_password": "pw"}},
            }
        }
        ports = {"localhost": {"database": {"svc-db-postgres": "5432"}}}
        vars_ = {
            "applications": applications,
            "ports": ports,
            "DIR_COMPOSITIONS": "/opt/compose/",
        }

        lookup = self._make_lookup(vars_)

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            out = lookup.run(["web-app-foo"], variables=vars_)[0]

        self.assertFalse(out["enabled"])
        self.assertFalse(out["shared"])
        self.assertFalse(out["local"])

        self.assertEqual(out.get("id", ""), "")

        self.assertEqual(out["type"], "")
        self.assertEqual(out["name"], "foo")
        self.assertEqual(out["username"], "foo")
        self.assertEqual(out["host"], "")
        self.assertEqual(out["network"], "")
        self.assertEqual(out["port"], "")
        self.assertEqual(out["env"], "")
        self.assertEqual(out["url_jdbc"], "")
        self.assertEqual(out["url_full"], "")
        self.assertEqual(out["volume"], "")
        self.assertEqual(out["image"], "")
        self.assertEqual(out["version"], "")
        self.assertEqual(out["reach_host"], "127.0.0.1")

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            self.assertEqual(
                lookup.run(["web-app-foo", "url_full"], variables=vars_)[0], ""
            )

    def test_postgres_dedicated_matches_helper_variables_definition(self):
        applications = {
            "web-app-foo": {
                "services": {"postgres": {"enabled": True, "shared": False}},
                "secrets": {"credentials": {"database_password": "pw"}},
            },
            "svc-db-postgres": {
                "services": {
                    "postgres": {
                        "name": "postgres-central",
                        "image": "postgis/postgis",
                        "version": "16",
                        "ports": {"local": {"postgres": "5432"}},
                    }
                }
            },
        }
        ports = {"localhost": {"database": {"svc-db-postgres": "5432"}}}
        vars_ = {
            "applications": applications,
            "ports": ports,
            "DIR_COMPOSITIONS": "/opt/compose/",
        }

        lookup = self._make_lookup(vars_)

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            out = lookup.run(["web-app-foo"], variables=vars_)[0]

        self.assertTrue(out["enabled"])
        self.assertFalse(out["shared"])
        self.assertTrue(out["local"])
        self.assertTrue(out["managed"])

        self.assertEqual(out["id"], "svc-db-postgres")

        self.assertEqual(out["type"], "postgres")
        self.assertEqual(out["name"], "foo")
        self.assertEqual(out["username"], "foo")
        self.assertEqual(out["host"], "database")
        self.assertEqual(out["container"], "foo-database")
        self.assertEqual(out["network"], "foo")
        self.assertEqual(out["password"], "pw")
        self.assertEqual(out["port"], "5432")
        self.assertEqual(out["env"], "/opt/compose/foo/.env/postgres.env")
        self.assertEqual(out["initdb_dir"], "/opt/compose/foo/.initdb.d/")
        self.assertEqual(out["build_dir"], "/opt/compose/foo/.postgres-build/")
        self.assertEqual(out["url_jdbc"], "jdbc:postgresql://database:5432/foo")
        self.assertEqual(out["url_full"], "postgres://foo:pw@database:5432/foo")
        self.assertEqual(out["volume"], "foo_database")
        self.assertEqual(out["image"], "postgis/postgis")
        self.assertEqual(out["version"], "16")
        self.assertEqual(out["reach_host"], "127.0.0.1")
        self.assertEqual(out["instance"], "foo")

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            self.assertEqual(
                lookup.run(["web-app-foo", "url_full"], variables=vars_)[0],
                "postgres://foo:pw@database:5432/foo",
            )
            self.assertEqual(
                lookup.run(["web-app-foo", "port"], variables=vars_)[0],
                "5432",
            )

    def test_dedicated_with_name_override_is_not_managed(self):
        applications = {
            "web-app-foo": {
                "services": {
                    "postgres": {
                        "enabled": True,
                        "shared": False,
                        "name": "foo-postgres-1",
                    }
                },
                "credentials": {"database_password": "pw"},
            },
            "svc-db-postgres": {
                "services": {
                    "postgres": {
                        "name": "postgres-central",
                        "image": "postgis/postgis",
                        "version": "16",
                        "ports": {"local": {"postgres": "5432"}},
                    }
                }
            },
        }
        ports = {"localhost": {"database": {"svc-db-postgres": "5432"}}}
        vars_ = {
            "applications": applications,
            "ports": ports,
            "DIR_COMPOSITIONS": "/opt/compose/",
        }

        lookup = self._make_lookup(vars_)

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            out = lookup.run(["web-app-foo"], variables=vars_)[0]

        self.assertTrue(out["enabled"])
        self.assertFalse(out["shared"])
        self.assertTrue(out["local"])
        self.assertFalse(out["managed"])

    def test_postgres_shared_uses_central_name_for_host_instance_container_volume(self):
        applications = {
            "web-app-foo": {
                "services": {"postgres": {"enabled": True, "shared": True}},
                "secrets": {"credentials": {"database_password": "pw"}},
            },
            "svc-db-postgres": {
                "services": {
                    "postgres": {
                        "name": "postgres-central",
                        "version": "16",
                        "ports": {"local": {"postgres": "5432"}},
                    }
                }
            },
        }
        ports = {"localhost": {"database": {"svc-db-postgres": "5432"}}}
        vars_ = {
            "applications": applications,
            "ports": ports,
            "DIR_COMPOSITIONS": "/opt/compose/",
        }

        lookup = self._make_lookup(vars_)

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            out = lookup.run(["web-app-foo"], variables=vars_)[0]

        self.assertTrue(out["enabled"])
        self.assertTrue(out["shared"])
        self.assertFalse(out["local"])
        self.assertFalse(out["managed"])

        self.assertEqual(out["id"], "svc-db-postgres")

        self.assertEqual(out["host"], "postgres-central")
        self.assertEqual(out["instance"], "postgres-central")

        self.assertEqual(out["container"], "postgres")
        self.assertEqual(out["network"], "postgres")

        self.assertEqual(out["volume"], "postgres-central")

        self.assertEqual(out["url_jdbc"], "jdbc:postgresql://postgres-central:5432/foo")
        self.assertEqual(out["url_full"], "postgres://foo:pw@postgres-central:5432/foo")

    def test_mariadb_jdbc_scheme_stays_mariadb(self):
        applications = {
            "web-app-foo": {
                "services": {"mariadb": {"enabled": True, "shared": False}},
                "secrets": {"credentials": {"database_password": "pw"}},
            },
            "svc-db-mariadb": {
                "services": {
                    "mariadb": {
                        "name": "mariadb-central",
                        "version": "11.4",
                        "ports": {"local": {"mariadb": "3306"}},
                    }
                }
            },
        }
        ports = {"localhost": {"database": {"svc-db-mariadb": "3306"}}}
        vars_ = {
            "applications": applications,
            "ports": ports,
            "DIR_COMPOSITIONS": "/opt/compose/",
        }

        lookup = self._make_lookup(vars_)

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            out = lookup.run(["web-app-foo"], variables=vars_)[0]

        self.assertTrue(out["enabled"])
        self.assertFalse(out["shared"])
        self.assertTrue(out["local"])

        self.assertEqual(out["id"], "svc-db-mariadb")

        self.assertEqual(out["type"], "mariadb")
        self.assertEqual(out["host"], "database")
        self.assertEqual(out["port"], "3306")
        self.assertEqual(out["env"], "/opt/compose/foo/.env/mariadb.env")
        self.assertEqual(out["url_jdbc"], "jdbc:mariadb://database:3306/foo")
        self.assertEqual(out["url_full"], "mariadb://foo:pw@database:3306/foo")

    def test_version_override_on_consumer_wins_over_default(self):
        applications = {
            "web-app-foo": {
                "services": {
                    "postgres": {
                        "enabled": True,
                        "shared": False,
                        "version": "15",
                    }
                },
                "secrets": {"credentials": {"database_password": "pw"}},
            },
            "svc-db-postgres": {
                "services": {"postgres": {"name": "postgres-central", "version": "16"}}
            },
        }
        ports = {"localhost": {"database": {"svc-db-postgres": "5432"}}}
        vars_ = {
            "applications": applications,
            "ports": ports,
            "DIR_COMPOSITIONS": "/opt/compose/",
        }

        lookup = self._make_lookup(vars_)

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            out = lookup.run(["web-app-foo"], variables=vars_)[0]

        self.assertTrue(out["enabled"])
        self.assertFalse(out["shared"])

        self.assertEqual(out["id"], "svc-db-postgres")

        self.assertEqual(out["version"], "15")

    def _version_with_kept_major(self, *, shared: bool, version: str) -> str:
        vars_ = {
            "applications": {
                "web-app-foo": {
                    "services": {"postgres": {"enabled": True, "shared": shared}},
                    "secrets": {"credentials": {"database_password": "pw"}},
                },
                "svc-db-postgres": {
                    "services": {
                        "postgres": {"name": "postgres-central", "version": version}
                    }
                },
            },
            "ports": {"localhost": {"database": {"svc-db-postgres": "5432"}}},
            "DIR_COMPOSITIONS": "/opt/compose/",
            "dedicated_postgres_majors": {"web-app-foo": "18"},
        }
        lookup = self._make_lookup(vars_)
        with mock.patch.object(
            self.db_lookup_mod, "entity_name", side_effect=self._fake_entity_name
        ):
            return lookup.run(["web-app-foo"], variables=vars_)[0]["version"]

    def test_a_kept_major_replaces_the_pinned_one_of_an_own_database(self):
        self.assertEqual(
            "18-bookworm",
            self._version_with_kept_major(shared=False, version="19.1-bookworm"),
        )

    def test_a_kept_major_never_reaches_the_shared_database(self):
        self.assertEqual("19", self._version_with_kept_major(shared=True, version="19"))

    def _own_postgres(
        self, want: str, *, consumer: dict, provider: dict, kept=None, nodes=None
    ):
        vars_ = {
            "applications": {
                "web-app-foo": {
                    "services": {
                        "postgres": {"enabled": True, "shared": False, **consumer}
                    }
                },
                "svc-db-postgres": {"services": {"postgres": provider}},
            },
            "DIR_COMPOSITIONS": "/opt/compose/",
            "dedicated_postgres_majors": kept or {},
            "dedicated_postgres_nodes": nodes or {},
        }
        lookup = self._make_lookup(vars_)
        with mock.patch.object(
            self.db_lookup_mod, "entity_name", side_effect=self._fake_entity_name
        ):
            return lookup.run(["web-app-foo", want], variables=vars_)[0]

    def test_only_an_own_database_is_bound_to_the_node_with_its_data(self):
        for shared, node in ((False, "id-w"), (True, "")):
            with self.subTest(shared=shared):
                self.assertEqual(
                    node,
                    self._own_postgres(
                        "node",
                        consumer={"shared": shared},
                        provider={"version": "19"},
                        nodes={"web-app-foo": "id-w"},
                    ),
                )

    def test_the_pinned_version_outlives_a_kept_major(self):
        for consumer, pinned in (({}, "19-bookworm"), ({"version": "20"}, "20")):
            with self.subTest(consumer=consumer):
                self.assertEqual(
                    pinned,
                    self._own_postgres(
                        "pinned_version",
                        consumer=consumer,
                        provider={"version": "19-bookworm"},
                        kept={"web-app-foo": "18"},
                    ),
                )

    def test_the_application_decides_over_the_default_whether_its_major_moves(self):
        for own, default in ((True, False), (False, True)):
            with self.subTest(own=own):
                self.assertIs(
                    own,
                    self._own_postgres(
                        "move_major",
                        consumer={"upgrade": {"move_major": own}},
                        provider={"upgrade": {"move_major": default}},
                    ),
                )

    def test_an_application_without_the_setting_follows_the_default(self):
        self.assertIs(
            True,
            self._own_postgres(
                "move_major",
                consumer={},
                provider={"upgrade": {"move_major": True}},
            ),
        )

    def test_a_missing_or_unclear_move_setting_fails_with_its_name(self):
        for provider in ({}, {"upgrade": {"move_major": "yes"}}):
            with (
                self.subTest(provider=provider),
                self.assertRaisesRegex(
                    AnsibleError,
                    r"applications\.web-app-foo\.services\.postgres\.upgrade\.move_major",
                ),
            ):
                self._own_postgres("move_major", consumer={}, provider=provider)

    def test_image_override_on_consumer_wins_over_default(self):
        applications = {
            "web-app-foo": {
                "services": {
                    "postgres": {
                        "enabled": True,
                        "shared": False,
                        "image": "postgres",
                        "version": "17",
                    }
                },
                "credentials": {"database_password": "pw"},
            },
            "svc-db-postgres": {
                "services": {
                    "postgres": {
                        "name": "postgres-central",
                        "image": "postgis/postgis",
                        "version": "16",
                    }
                }
            },
        }
        ports = {"localhost": {"database": {"svc-db-postgres": "5432"}}}
        vars_ = {
            "applications": applications,
            "ports": ports,
            "DIR_COMPOSITIONS": "/opt/compose/",
        }

        lookup = self._make_lookup(vars_)

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            out = lookup.run(["web-app-foo"], variables=vars_)[0]

        self.assertEqual(out["image"], "postgres")
        self.assertEqual(out["version"], "17")

    def test_local_flag_for_variant_disabling_dedicated_db(self):
        applications = {
            "web-app-foo": {
                "services": {"postgres": {"enabled": False, "shared": False}},
                "secrets": {"credentials": {"database_password": "pw"}},
            }
        }
        ports = {"localhost": {"database": {"svc-db-postgres": "5432"}}}
        vars_ = {
            "applications": applications,
            "ports": ports,
            "DIR_COMPOSITIONS": "/opt/compose/",
        }

        lookup = self._make_lookup(vars_)

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            out = lookup.run(["web-app-foo"], variables=vars_)[0]

        self.assertFalse(out["enabled"])
        self.assertFalse(out["shared"])
        self.assertFalse(out["local"])
        self.assertEqual(out["host"], "")

        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            self.assertFalse(lookup.run(["web-app-foo", "local"], variables=vars_)[0])

    def test_multiple_database_services_raise(self):
        applications = {
            "web-app-foo": {
                "services": {
                    "mariadb": {"enabled": True, "shared": False},
                    "postgres": {"enabled": True, "shared": False},
                }
            }
        }
        vars_ = {
            "applications": applications,
            "ports": {"localhost": {"database": {}}},
            "DIR_COMPOSITIONS": "/opt/compose/",
        }

        lookup = self._make_lookup(vars_)

        with self.assertRaises(AnsibleError):
            lookup.run(["web-app-foo"], variables=vars_)

    def test_a_dedicated_engine_keeps_the_name_its_role_declares(self):
        applications = {
            "web-app-foo": {
                "services": {
                    "postgres": {
                        "enabled": True,
                        "shared": False,
                        "name": "foo-postgres-1",
                    }
                },
                "secrets": {"credentials": {"database_password": "pw"}},
            },
            "svc-db-postgres": {
                "services": {
                    "postgres": {"version": "16", "ports": {"local": {"postgres": ""}}}
                }
            },
        }
        vars_ = {
            "applications": applications,
            "ports": {"localhost": {"database": {"svc-db-postgres": "5432"}}},
            "DIR_COMPOSITIONS": "/opt/compose/",
        }
        self.assertEqual(self._resolve(vars_)["container"], "foo-postgres-1")

    def _mode_vars(self, shared, **extra):
        applications = {
            "web-app-foo": {
                "services": {"postgres": {"enabled": True, "shared": shared}},
                "secrets": {"credentials": {"database_password": "pw"}},
            },
            "svc-db-postgres": {
                "services": {
                    "postgres": {
                        "name": "postgres",
                        "version": "16",
                        "ports": {"local": {"postgres": ""}},
                    }
                }
            },
        }
        return {
            "applications": applications,
            "ports": {"localhost": {"database": {"svc-db-postgres": "5432"}}},
            "DIR_COMPOSITIONS": "/opt/compose/",
            **extra,
        }

    def _dedicated_vars(self, **extra):
        return self._mode_vars(False, **extra)

    def _resolve(self, vars_):
        lookup = self._make_lookup(vars_)
        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            return lookup.run(["web-app-foo"], variables=vars_)[0]

    def test_swarm_names_the_service_after_the_stack(self):
        out = self._resolve(self._dedicated_vars(DEPLOYMENT_MODE="swarm"))
        self.assertEqual(out["service_name"], "foo_database")
        self.assertIn("resolve-container-id", out["address"])

    def test_compose_mode_force_beats_the_cluster_mode(self):
        out = self._resolve(
            self._dedicated_vars(DEPLOYMENT_MODE="swarm", compose_mode_force="compose")
        )
        self.assertEqual(out["service_name"], "database")
        self.assertEqual(out["address"], out["container"])

    def test_an_empty_force_falls_back_to_the_cluster_mode(self):
        out = self._resolve(
            self._dedicated_vars(DEPLOYMENT_MODE="swarm", compose_mode_force="")
        )
        self.assertEqual(out["service_name"], "foo_database")

    def test_a_consumers_force_does_not_reach_the_central_engine(self):
        out = self._resolve(
            self._mode_vars(True, DEPLOYMENT_MODE="swarm", compose_mode_force="compose")
        )
        self.assertEqual(out["service_name"], "postgres_postgres")

    def _kubernetes_vars(self, shared=True, write_service="postgres-rw"):
        vars_ = self._mode_vars(shared, DEPLOYMENT_MODE="kubernetes")
        engine = vars_["applications"]["svc-db-postgres"]["services"]["postgres"]
        engine["modes"] = {"kubernetes": {"write_service": write_service}}
        engine["cluster"] = {"name": "main"}
        return vars_

    def test_kubernetes_changes_only_the_host(self):
        out = self._resolve(self._kubernetes_vars())
        plain = self._resolve(self._mode_vars(True))
        host = "postgres-rw.svc-db-postgres.svc"
        self.assertEqual(out["host"], host)
        self.assertIn(f"@{host}:", out["url_full"])
        self.assertIn(f"//{host}:", out["url_jdbc"])
        for key in ("name", "username", "password", "port", "volume", "instance"):
            with self.subTest(key=key):
                self.assertEqual(out[key], plain[key])

    def test_kubernetes_keeps_a_dedicated_database_in_the_role(self):
        out = self._resolve(self._kubernetes_vars(shared=False))
        self.assertEqual(out["host"], "database")

    def test_kubernetes_names_the_pod_of_a_dedicated_database(self):
        vars_ = self._kubernetes_vars(shared=False)
        whole = self._resolve(vars_)
        for want in ("address", "client", "client_service", "container"):
            with self.subTest(want=want):
                self.assertIn("web-app-foo/database", self._resolve_want(vars_, want))
                self.assertEqual(self._resolve_want(vars_, want), whole[want])
        plain = self._resolve(self._mode_vars(False))
        self.assertEqual(
            whole["client"],
            plain["client"].replace(plain["address"], "web-app-foo/database"),
        )

    def test_kubernetes_publishes_no_port_of_a_dedicated_database(self):
        vars_ = self._kubernetes_vars(shared=False)
        for want in ("reach_host", "service_name"):
            with self.subTest(want=want), self.assertRaises(AnsibleError):
                self._resolve_want(vars_, want)

    def test_kubernetes_tells_the_central_database_from_one_of_the_role(self):
        central, own = (
            self._resolve(self._kubernetes_vars(shared=shared))
            for shared in (True, False)
        )
        self.assertEqual("postgres-rw.svc-db-postgres.svc", central["host"])
        self.assertEqual("database", own["host"])
        for want in ("address", "client_service", "container"):
            with self.subTest(want=want):
                self.assertEqual("", central[want])
                self.assertEqual("web-app-foo/database", own[want])
        self.assertIn("svc-db-postgres", central["client"])
        self.assertNotIn("svc-db-postgres", own["client"])

    def test_kubernetes_names_no_container(self):
        vars_ = self._kubernetes_vars()
        self.assertEqual(self._resolve(vars_)["address"], "")
        for want in {*self.db_lookup_mod.CONTAINER_WANTS} - {"client"}:
            with self.subTest(want=want), self.assertRaises(AnsibleError):
                self._resolve_want(vars_, want)

    def test_kubernetes_needs_the_name_of_the_cluster_for_its_client(self):
        vars_ = self._kubernetes_vars()
        del vars_["applications"]["svc-db-postgres"]["services"]["postgres"]["cluster"]
        for want in ("client", "all"):
            with (
                self.subTest(want=want),
                self.assertRaisesRegex(AnsibleError, "cluster.name"),
            ):
                self._resolve_want(vars_, want)

    def test_kubernetes_reaches_the_writer_as_administrator(self):
        vars_ = self._kubernetes_vars()
        text = self._resolve_want(vars_, "client")
        call = text.split()
        self.assertEqual(call[:2], ["container", "exec"])
        self.assertEqual(call[-2:], ["main-rw.svc-db-postgres.svc", "psql"])
        self.assertEqual(text, self._resolve(vars_)["client"])

    def test_kubernetes_needs_the_write_service(self):
        with self.assertRaisesRegex(AnsibleError, "write_service"):
            self._resolve(self._kubernetes_vars(write_service=""))

    def _ha_vars(self, hosts=("m1", "m2", "m3"), **extra):
        return self._mode_vars(
            True,
            DEPLOYMENT_MODE="swarm",
            BIN_RESOLVE_DB_PRIMARY="/usr/bin/resolve-db-primary",
            groups={"svc-db-postgres": list(hosts), "svc-swarm-node": list(hosts)},
            **extra,
        )

    def _resolve_want(self, vars_, want):
        lookup = self._make_lookup(vars_)
        with mock.patch.object(
            self.db_lookup_mod,
            "entity_name",
            side_effect=self._fake_entity_name,
        ):
            return lookup.run(["web-app-foo", want], variables=vars_)[0]

    def test_ha_host_keeps_todays_endpoint_name(self):
        out = self._resolve(self._ha_vars())
        self.assertEqual(out["host"], "postgres")

    def test_ha_service_name_never_names_the_endpoint(self):
        out = self._resolve(self._ha_vars())
        self.assertNotEqual(out["service_name"], "postgres_postgres")

    def test_ha_service_name_raises_when_asked_directly(self):
        with self.assertRaises(AnsibleError):
            self._resolve_want(self._ha_vars(), "service_name")

    def test_ha_address_resolves_the_primary_at_call_time(self):
        out = self._resolve(self._ha_vars())
        self.assertEqual(
            out["address"], '"$(/usr/bin/resolve-db-primary postgres postgres)"'
        )
        self.assertEqual(out["container"], "")

    def test_ha_container_raises_when_asked_directly(self):
        with self.assertRaises(AnsibleError):
            self._resolve_want(self._ha_vars(), "container")

    def test_ha_reach_host_raises(self):
        with self.assertRaises(AnsibleError):
            self._resolve_want(self._ha_vars(), "reach_host")

    def test_standalone_client_runs_in_the_engine_service_over_its_socket(self):
        out = self._resolve(self._mode_vars(True, DEPLOYMENT_MODE="swarm"))
        self.assertEqual(out["client_service"], out["service_name"])
        self.assertEqual((out["client_host"], out["client_port"]), ("", ""))

    def test_ha_client_runs_in_the_stack_hosts_instance_against_the_endpoint(self):
        vars_ = self._ha_vars(STACK_HOST="m2")
        vars_["applications"]["svc-db-postgres"]["services"]["postgres"]["ports"][
            "local"
        ]["postgres"] = "5432"
        for want, expected in (
            ("client_service", "postgres_postgres-m2"),
            ("client_host", "postgres"),
            ("client_port", "5432"),
        ):
            with self.subTest(want=want):
                self.assertEqual(self._resolve_want(vars_, want), expected)

    def test_ha_client_falls_back_to_the_first_instance(self):
        out = self._resolve(self._ha_vars(STACK_HOST="elsewhere"))
        self.assertEqual(out["client_service"], "postgres_postgres-m1")

    def test_single_host_swarm_keeps_standalone_values(self):
        ha_off = self._resolve(self._ha_vars(hosts=("m1",)))
        plain = self._resolve(self._mode_vars(True, DEPLOYMENT_MODE="swarm"))
        self.assertEqual(ha_off, plain)
        self.assertEqual(ha_off["reach_host"], "127.0.0.1")
        self.assertIn("resolve-container-id", ha_off["address"])

    def test_ha_does_not_touch_a_dedicated_database(self):
        vars_ = self._dedicated_vars(
            DEPLOYMENT_MODE="swarm",
            groups={
                "svc-db-postgres": ["m1", "m2", "m3"],
                "svc-swarm-node": ["m1", "m2", "m3"],
            },
        )
        out = self._resolve(vars_)
        self.assertEqual(out["service_name"], "foo_database")
        self.assertEqual(out["container"], "foo-database")
        self.assertEqual(self._resolve_want(vars_, "own_container"), "foo-database")
        self.assertEqual(self._resolve_want(vars_, "reach_host"), "127.0.0.1")

    def test_a_central_database_has_no_container_of_its_own(self):
        for form, vars_ in (("ha", self._ha_vars()), ("one", self._mode_vars(True))):
            with self.subTest(form=form):
                self.assertEqual(self._resolve_want(vars_, "own_container"), "")

    REFERENCE = "kv/platform/web-app-foo#database_password"

    def _openbao_vars(self):
        vars_ = self._dedicated_vars()
        vars_["applications"]["web-app-foo"]["secrets"]["credentials"] = {
            "database_password": {"openbao": self.REFERENCE}
        }
        return vars_

    def test_an_openbao_password_is_the_secret_it_references(self):
        store = mock.MagicMock()
        store.read.return_value = "s3cr'et"
        with mock.patch.object(openbao_client, "session_client", return_value=store):
            out = self._resolve(self._openbao_vars())
            url_full = self._resolve_want(self._openbao_vars(), "url_full")
        self.assertEqual(out["password"], "s3cr'et")
        self.assertEqual(url_full, "postgres://foo:s3cr'et@database:/foo")
        self.assertEqual(
            [str(call.args[0]) for call in store.read.call_args_list],
            [self.REFERENCE, self.REFERENCE],
        )

    def test_a_value_beside_the_password_reads_no_openbao(self):
        unreachable = openbao_client.OpenBaoError("no BAO_ADDR outside a deploy")
        with mock.patch.object(
            openbao_client, "session_client", side_effect=unreachable
        ):
            for want, expected in (("host", "database"), ("username", "foo")):
                with self.subTest(want=want):
                    self.assertEqual(
                        self._resolve_want(self._openbao_vars(), want), expected
                    )
            with self.assertRaisesRegex(AnsibleError, "no BAO_ADDR"):
                self._resolve_want(self._openbao_vars(), "password")


if __name__ == "__main__":
    unittest.main()
