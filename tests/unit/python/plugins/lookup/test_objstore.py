# covers: ansible.cfg meta/categories.yml plugins/lookup/minio.py plugins/lookup/objstore.py roles/** utils/annotations/__init__.py utils/annotations/message.py utils/cache/__init__.py utils/cache/base.py utils/cache/errors.py utils/cache/files.py utils/cache/gitignore.py utils/cache/yaml.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/manager/__init__.py utils/manager/credential_key.py utils/manager/value_generator.py utils/paths.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/config.py utils/roles/categories.py utils/roles/custom.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py utils/templating/__init__.py utils/templating/ansible.py utils/templating/expr.py utils/tls/common.py
"""Unit tests for ``plugins/lookup/objstore.py``.

The lookup branches on which object-store engine (seaweedfs|minio) the
consumer has enabled and yields a uniform S3 connection payload.
``get_merged_applications`` is mocked so the tests stay hermetic.
"""

import importlib.util
import unittest
import unittest.mock as mock
from typing import ClassVar

from ansible.errors import AnsibleError
from ansible.parsing.vault import (
    EncryptedString,
    VaultLib,
    VaultSecret,
    VaultSecretsContext,
)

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


class ObjstoreLookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module("plugins/lookup/objstore.py", "lookup_objstore")

    def _make_lookup(self, available_vars: dict):
        lm = self.mod.LookupModule()
        lm._templar = _DummyTemplar(available_vars)
        lm._loader = mock.MagicMock()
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

    def _run(self, terms, applications, vars_=None):
        if vars_ is None:
            vars_ = {"DIR_COMPOSITIONS": "/opt/compose/"}
        lookup = self._make_lookup(vars_)
        with (
            mock.patch.object(self.mod, "lookup_loader") as loader_mock,
            mock.patch.object(
                self.mod, "entity_name", side_effect=self._fake_entity_name
            ),
        ):
            loader_mock.get.return_value = mock.MagicMock(
                run=lambda *_a, **_k: [applications]
            )
            return lookup.run(terms, variables=vars_)

    def test_invalid_terms_raises(self):
        with self.assertRaises(AnsibleError):
            self._run([], {})

        with self.assertRaises(AnsibleError):
            self._run(["a", "b", "c"], {})

    def test_empty_consumer_id_raises(self):
        with self.assertRaises(AnsibleError):
            self._run(["   "], {})

    def test_missing_dir_compositions_raises(self):
        with self.assertRaises(AnsibleError):
            self._run(["web-app-foo"], {"web-app-foo": {"services": {}}}, vars_={})

    def test_no_engine_enabled_returns_disabled_payload(self):
        applications = {"web-app-foo": {"services": {}}}

        out = self._run(["web-app-foo"], applications)[0]

        self.assertEqual(out["id"], "")
        self.assertEqual(out["engine"], "")
        self.assertFalse(out["enabled"])
        self.assertFalse(out["shared"])
        self.assertFalse(out["local"])
        self.assertEqual(out["host"], "")
        self.assertEqual(out["port"], "")
        self.assertEqual(out["network"], "")
        self.assertEqual(out["container"], "")
        self.assertEqual(out["bucket"], "foo")
        self.assertEqual(out["access_key"], "foo")
        self.assertEqual(out["secret_key"], "")
        self.assertEqual(out["region"], "us-east-1")
        self.assertEqual(out["env"], "")
        self.assertEqual(out["volume"], "")
        self.assertEqual(out["endpoint"], "")
        self.assertEqual(out["url"], "")
        self.assertEqual(out["public_domain"], "")
        self.assertEqual(out["public_bucket"], "")
        self.assertEqual(out["public_endpoint"], "")
        self.assertEqual(out["public_url"], "")
        self.assertEqual(out["public_scheme"], "")
        self.assertEqual(out["relative_url"], "")
        self.assertEqual(out["reach_host"], "127.0.0.1")

        self.assertEqual(self._run(["web-app-foo", "url"], applications)[0], "")

    def test_seaweedfs_shared_uses_central_provider_values(self):
        applications = {
            "web-app-foo": {
                "services": {"seaweedfs": {"enabled": True, "shared": True}},
                "secrets": {"credentials": {"objstore_secret_key": "sk"}},
            },
            "web-svc-seaweedfs": {
                "services": {
                    "seaweedfs": {"name": "seaweedfs-central", "api_port": 8334}
                },
                "domains": {"canonical": {"api": "api.seaweedfs.s3.example.com"}},
            },
        }

        out = self._run(["web-app-foo"], applications)[0]

        self.assertEqual(out["id"], "web-svc-seaweedfs")
        self.assertEqual(out["engine"], "seaweedfs")
        self.assertTrue(out["enabled"])
        self.assertTrue(out["shared"])
        self.assertFalse(out["local"])
        self.assertEqual(out["host"], "seaweedfs-central")
        self.assertEqual(out["port"], 8334)
        self.assertEqual(out["network"], "seaweedfs")
        self.assertEqual(out["container"], "seaweedfs-central")
        self.assertEqual(out["volume"], "")
        self.assertEqual(out["endpoint"], "seaweedfs-central:8334")
        self.assertEqual(out["url"], "http://seaweedfs-central:8334")
        self.assertEqual(out["public_domain"], "api.seaweedfs.s3.example.com")
        self.assertEqual(out["public_bucket"], "api.seaweedfs.s3.example.com/foo")
        self.assertEqual(out["public_endpoint"], "https://api.seaweedfs.s3.example.com")
        self.assertEqual(out["public_url"], "https://api.seaweedfs.s3.example.com/foo")
        self.assertEqual(
            out["relative_url"],
            "",
            "a bucket without anonymous read gets no same-origin route",
        )

        self.assertEqual(
            self._run(["web-app-foo", "url"], applications)[0],
            "http://seaweedfs-central:8334",
        )

    def test_named_canonical_siblings_do_not_win_over_the_api(self):
        applications = {
            "web-app-foo": {
                "services": {"minio": {"enabled": True, "shared": True}},
                "secrets": {"credentials": {"objstore_secret_key": "sk"}},
            },
            "web-app-minio": {
                "services": {"minio": {"name": "minio-central"}},
                "domains": {
                    "canonical": {
                        "console": "console.minio.s3.example.com",
                        "api": "api.minio.s3.example.com",
                    }
                },
            },
        }

        out = self._run(["web-app-foo"], applications)[0]

        self.assertEqual(out["public_domain"], "api.minio.s3.example.com")
        self.assertEqual(out["public_endpoint"], "https://api.minio.s3.example.com")

    def test_credentialed_url_percent_encodes_both_halves(self):
        applications = {
            "web-app-foo": {
                "services": {"seaweedfs": {"enabled": True, "shared": True}},
                "secrets": {"credentials": {"objstore_secret_key": "a/b+c=d"}},
            },
            "web-svc-seaweedfs": {
                "services": {
                    "seaweedfs": {"name": "seaweedfs-central", "api_port": 8334}
                },
            },
        }

        out = self._run(["web-app-foo"], applications)[0]

        self.assertEqual(
            out["credentialed_url"],
            "http://foo:a%2Fb%2Bc%3Dd@seaweedfs-central:8334",
        )
        self.assertEqual(out["url"], "http://seaweedfs-central:8334")

    def test_a_vaulted_secret_key_resolves_like_a_rendered_one(self):
        secrets = [("default", VaultSecret(b"unit-test-vault-password"))]
        ciphertext = VaultLib(secrets).encrypt("a/b+c=d").decode()
        applications = {
            "web-app-foo": {
                "services": {"seaweedfs": {"enabled": True, "shared": True}},
                "secrets": {
                    "credentials": {
                        "objstore_secret_key": EncryptedString(ciphertext=ciphertext)
                    }
                },
            },
            "web-svc-seaweedfs": {
                "services": {
                    "seaweedfs": {"name": "seaweedfs-central", "api_port": 8334}
                },
            },
        }

        with mock.patch.object(
            VaultSecretsContext, "_current", VaultSecretsContext(secrets)
        ):
            out = self._run(["web-app-foo"], applications)[0]

        self.assertIs(True, out["enabled"])
        self.assertEqual(
            out["credentialed_url"],
            "http://foo:a%2Fb%2Bc%3Dd@seaweedfs-central:8334",
        )
        self.assertIsInstance(out["secret_key"], str)

    def test_an_openbao_secret_key_resolves_like_a_rendered_one(self):
        reference = "kv/platform/web-app-foo#objstore_secret_key"
        applications = {
            "web-app-foo": {
                "services": {"seaweedfs": {"enabled": True, "shared": True}},
                "secrets": {
                    "credentials": {"objstore_secret_key": {"openbao": reference}}
                },
            },
            "web-svc-seaweedfs": {
                "services": {
                    "seaweedfs": {"name": "seaweedfs-central", "api_port": 8334}
                },
            },
        }
        store = mock.MagicMock()
        store.read.return_value = "a/b+c=d"

        with mock.patch.object(openbao_client, "session_client", return_value=store):
            out = self._run(["web-app-foo"], applications)[0]

        self.assertEqual(
            out["credentialed_url"],
            "http://foo:a%2Fb%2Bc%3Dd@seaweedfs-central:8334",
        )
        self.assertEqual(out["secret_key"], "a/b+c=d")
        (read,) = store.read.call_args_list
        self.assertEqual(str(read.args[0]), reference)

    def test_a_value_beside_the_secret_reads_no_openbao(self):
        applications = {
            "web-app-foo": {
                "services": {"seaweedfs": {"enabled": True, "shared": True}},
                "secrets": {
                    "credentials": {
                        "objstore_secret_key": {"openbao": "kv/platform/foo#key"}
                    }
                },
            },
            "web-svc-seaweedfs": {"services": {"seaweedfs": {}}},
        }
        unreachable = openbao_client.OpenBaoError("no BAO_ADDR outside a deploy")
        with mock.patch.object(
            openbao_client, "session_client", side_effect=unreachable
        ):
            for want, expected in (("bucket", "foo"), ("region", "us-east-1")):
                with self.subTest(want=want):
                    self.assertEqual(
                        self._run(["web-app-foo", want], applications)[0], expected
                    )
            with self.assertRaisesRegex(AnsibleError, "no BAO_ADDR"):
                self._run(["web-app-foo", "credentialed_url"], applications)

    def test_credentialed_url_is_empty_without_an_engine(self):
        applications = {"web-app-foo": {"services": {}}}
        self.assertEqual(
            self._run(["web-app-foo", "credentialed_url"], applications)[0], ""
        )

    def test_public_url_scheme_follows_provider_tls(self):
        applications = {
            "web-app-foo": {
                "services": {"minio": {"enabled": True, "shared": True}},
                "secrets": {"credentials": {"objstore_secret_key": "sk"}},
            },
            "web-app-minio": {
                "services": {"minio": {"name": "minio-central"}},
                "server": {"tls": {"enabled": False}},
                "domains": {"canonical": {"api": "api.minio.s3.example.com"}},
            },
        }

        out = self._run(["web-app-foo"], applications)[0]

        self.assertEqual(out["public_domain"], "api.minio.s3.example.com")
        self.assertEqual(out["public_url"], "http://api.minio.s3.example.com/foo")

    def test_seaweedfs_dedicated_matches_embedded_instance(self):
        applications = {
            "web-app-foo": {
                "services": {"seaweedfs": {"enabled": True, "shared": False}},
                "secrets": {"credentials": {"objstore_secret_key": "sk"}},
            }
        }

        out = self._run(["web-app-foo"], applications)[0]

        self.assertEqual(out["id"], "web-svc-seaweedfs")
        self.assertEqual(out["engine"], "seaweedfs")
        self.assertTrue(out["enabled"])
        self.assertFalse(out["shared"])
        self.assertTrue(out["local"])
        self.assertEqual(out["host"], "seaweedfs")
        self.assertEqual(out["port"], 8333)
        self.assertEqual(out["network"], "foo")
        self.assertEqual(out["container"], "foo-seaweedfs")
        self.assertEqual(out["volume"], "foo_seaweedfs")
        self.assertEqual(out["url"], "http://seaweedfs:8333")
        self.assertEqual(out["env"], "/opt/compose/foo/.env/objstore.env")
        self.assertEqual(out["image"], "chrislusf/seaweedfs")
        self.assertEqual(out["version"], "latest")

    def test_minio_shared_defaults_port_9000(self):
        applications = {
            "web-app-foo": {
                "services": {"minio": {"enabled": True, "shared": True}},
                "secrets": {"credentials": {"objstore_secret_key": "sk"}},
            },
            "web-app-minio": {"services": {"minio": {"name": "minio-central"}}},
        }

        out = self._run(["web-app-foo"], applications)[0]

        self.assertEqual(out["id"], "web-app-minio")
        self.assertEqual(out["engine"], "minio")
        self.assertTrue(out["enabled"])
        self.assertTrue(out["shared"])
        self.assertFalse(out["local"])
        self.assertEqual(out["host"], "minio-central")
        self.assertEqual(out["port"], 9000)
        self.assertEqual(out["network"], "minio")
        self.assertEqual(out["url"], "http://minio-central:9000")

    def test_multiple_engines_enabled_raises(self):
        applications = {
            "web-app-foo": {
                "services": {
                    "seaweedfs": {"enabled": True, "shared": False},
                    "minio": {"enabled": True, "shared": False},
                }
            }
        }

        with self.assertRaises(AnsibleError):
            self._run(["web-app-foo"], applications)

    def test_secret_key_and_public_passthrough(self):
        applications = {
            "web-app-foo": {
                "services": {
                    "seaweedfs": {"enabled": True, "shared": False, "public": True}
                },
                "secrets": {"credentials": {"objstore_secret_key": "s3cr3t"}},
            }
        }

        out = self._run(["web-app-foo"], applications)[0]

        self.assertEqual(out["secret_key"], "s3cr3t")
        self.assertTrue(out["public"])
        self.assertFalse(out["object_acl"])
        self.assertEqual(out["access_key"], "foo")
        self.assertEqual(out["bucket"], "foo")

        self.assertEqual(
            self._run(["web-app-foo", "secret_key"], applications)[0], "s3cr3t"
        )

    def test_object_acl_passthrough(self):
        applications = {
            "web-app-foo": {
                "services": {
                    "seaweedfs": {
                        "enabled": True,
                        "shared": False,
                        "public": True,
                        "object_acl": True,
                    }
                },
            }
        }

        self.assertTrue(self._run(["web-app-foo"], applications)[0]["object_acl"])


class ObjstoreSameOriginProxyTests(unittest.TestCase):
    """Pins the rebase of the browser-facing values onto the consumer's own
    origin. web-svc-seaweedfs publishes no onion vhost (the tor-contract in its
    meta/services.yml), so a page served only on an onion reaches the provider's
    clearnet host through no route at all.
    """

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module("plugins/lookup/objstore.py", "lookup_objstore")

    PUBLIC_SHARED: ClassVar[dict] = {"enabled": True, "shared": True, "public": True}

    def _applications(self, consumer_seaweedfs: dict) -> dict:
        return {
            "web-app-foo": {
                "services": {"seaweedfs": consumer_seaweedfs},
                "secrets": {"credentials": {"objstore_secret_key": "sk"}},
            },
            "web-svc-seaweedfs": {
                "services": {"seaweedfs": {"name": "seaweedfs-central"}},
                "domains": {"canonical": {"api": "api.seaweedfs.s3.example.com"}},
            },
        }

    def _resolve(
        self, *, consumer_domains, consumer_web="http", consumer_seaweedfs=None
    ):
        vars_ = {"DIR_COMPOSITIONS": "/opt/compose/", "TLS_ENABLED": True}
        lm = self.mod.LookupModule()
        lm._templar = _DummyTemplar(vars_)
        lm._loader = mock.MagicMock()

        payloads = {
            "applications": self._applications(
                self.PUBLIC_SHARED if consumer_seaweedfs is None else consumer_seaweedfs
            ),
            "domains": {"web-app-foo": consumer_domains},
            "tls": {
                "domain": consumer_domains[0],
                "protocols": {"web": consumer_web},
            },
        }

        self.run_kwargs = {}

        def fake_get(name, **_kwargs):
            def run(_terms, **kwargs):
                self.run_kwargs[name] = kwargs
                return [payloads[name]]

            return mock.MagicMock(run=run)

        with (
            mock.patch.object(self.mod, "lookup_loader") as loader_mock,
            mock.patch.object(
                self.mod,
                "entity_name",
                side_effect=lambda r: r.split("-", 2)[-1],
            ),
        ):
            loader_mock.get.side_effect = fake_get
            return lm.run(["web-app-foo"], variables=vars_)[0]

    def test_an_onion_only_consumer_gets_the_bucket_on_its_own_origin(self):
        out = self._resolve(consumer_domains=["foo.abcdefghij.onion"])

        self.assertTrue(out["proxy_required"])
        self.assertEqual(out["proxy_prefix"], "/_infinito/objstore")
        self.assertEqual(
            out["public_url"],
            "http://foo.abcdefghij.onion/_infinito/objstore/foo",
            "the browser must dial the page's own origin, never the provider's "
            "clearnet host it cannot resolve through Tor",
        )
        self.assertEqual(
            out["public_endpoint"],
            "https://api.seaweedfs.s3.example.com",
            "a server-side S3 client runs in the container, which has no Tor "
            "resolver, so its endpoint must stay on the provider's own host",
        )
        self.assertEqual(
            (out["upstream_domain"], out["upstream_scheme"]),
            ("api.seaweedfs.s3.example.com", "https"),
            "the nginx fragment still has to reach the provider's own vhost, so "
            "the rebase must not overwrite the upstream it proxies to",
        )

    def test_an_onion_only_consumer_gets_the_scheme_of_its_own_origin(self):
        out = self._resolve(consumer_domains=["foo.abcdefghij.onion"])

        self.assertEqual(
            out["public_scheme"],
            "http",
            "a client that joins its own scheme to public_bucket must not dial "
            "https on an onion that maps no port 443",
        )
        self.assertEqual(
            f"{out['public_scheme']}://{out['public_bucket']}", out["public_url"]
        )

    def test_a_clearnet_consumer_keeps_the_provider_scheme(self):
        out = self._resolve(consumer_domains=["foo.example.com"], consumer_web="http")

        self.assertEqual(out["public_scheme"], "https")
        self.assertEqual(
            f"{out['public_scheme']}://{out['public_bucket']}", out["public_url"]
        )

    def test_the_consumer_origin_is_resolved_for_the_named_consumer(self):
        self._resolve(consumer_domains=["foo.abcdefghij.onion"])

        self.assertEqual(
            self.run_kwargs["tls"].get("consumer"),
            "web-app-foo",
            "sys-svc-objstore binds application_id to a template over this very "
            "lookup, so tls falling back to application_id recurses until Jinja "
            "gives up",
        )

    def test_a_clearnet_consumer_keeps_the_provider_host(self):
        out = self._resolve(consumer_domains=["foo.example.com"], consumer_web="https")

        self.assertFalse(
            out["proxy_required"],
            "a clearnet page reaches the provider directly, so no deployment "
            "pays for a proxy hop it does not need",
        )
        self.assertEqual(out["public_domain"], "api.seaweedfs.s3.example.com")
        self.assertEqual(out["public_url"], "https://api.seaweedfs.s3.example.com/foo")

    def test_a_consumer_on_both_families_keeps_the_provider_host(self):
        out = self._resolve(
            consumer_domains=["foo.example.com", "foo.abcdefghij.onion"],
        )

        self.assertFalse(out["proxy_required"])
        self.assertEqual(out["public_domain"], "api.seaweedfs.s3.example.com")

    def test_a_consumer_on_both_families_gets_a_same_origin_relative_url(self):
        out = self._resolve(
            consumer_domains=["foo.example.com", "foo.abcdefghij.onion"],
        )

        self.assertEqual(
            out["relative_url"],
            "/_infinito/objstore/foo",
            "one server-side setting serves the clearnet and the onion vhost, so "
            "only a host-relative path stays inside the network of the page",
        )
        self.assertTrue(out["relative_url"].startswith("/"))
        self.assertFalse(out["relative_url"].startswith("//"))
        self.assertNotIn("api.seaweedfs.s3.example.com", out["relative_url"])

    def test_a_clearnet_consumer_gets_the_same_relative_url(self):
        out = self._resolve(consumer_domains=["foo.example.com"], consumer_web="https")

        self.assertEqual(out["relative_url"], "/_infinito/objstore/foo")

    def test_a_private_bucket_gets_no_same_origin_route(self):
        out = self._resolve(
            consumer_domains=["foo.abcdefghij.onion"],
            consumer_seaweedfs={"enabled": True, "shared": True, "public": False},
        )

        self.assertEqual(
            out["relative_url"],
            "",
            "the route only fronts buckets with anonymous read",
        )
        self.assertFalse(out["proxy_required"])
        self.assertEqual(out["public_url"], "https://api.seaweedfs.s3.example.com/foo")

    def test_an_embedded_store_gets_no_same_origin_route(self):
        out = self._resolve(
            consumer_domains=["foo.example.com", "foo.abcdefghij.onion"],
            consumer_seaweedfs={"enabled": True, "shared": False, "public": True},
        )

        self.assertEqual(
            out["relative_url"],
            "",
            "the route loops back to the central provider's vhost, which holds "
            "no bucket of an embedded store",
        )


class MinioSecretTests(unittest.TestCase):
    REFERENCE = "kv/platform/web-app-foo#objstore_secret_key"
    APPLICATIONS: ClassVar[dict] = {
        "web-app-foo": {
            "services": {"minio": {"enabled": True, "shared": True}},
            "secrets": {"credentials": {"objstore_secret_key": {"openbao": REFERENCE}}},
        },
        "web-app-minio": {"services": {"minio": {"name": "minio-central"}}},
    }

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module("plugins/lookup/minio.py", "lookup_minio")

    def _run(self, terms):
        vars_ = {"DIR_COMPOSITIONS": "/opt/compose/"}
        lookup = self.mod.LookupModule()
        lookup._templar = _DummyTemplar(vars_)
        lookup._loader = mock.MagicMock()
        with mock.patch.object(self.mod, "lookup_loader") as loader_mock:
            loader_mock.get.return_value = mock.MagicMock(
                run=lambda *_a, **_k: [self.APPLICATIONS]
            )
            return lookup.run(terms, variables=vars_)[0]

    def test_an_openbao_secret_key_resolves_like_the_config_lookup(self):
        store = mock.MagicMock()
        store.read.return_value = "a/b+c=d"
        with mock.patch.object(openbao_client, "session_client", return_value=store):
            self.assertEqual(self._run(["web-app-foo", "secret_key"]), "a/b+c=d")
        (read,) = store.read.call_args_list
        self.assertEqual(str(read.args[0]), self.REFERENCE)

    def test_a_value_beside_the_secret_reads_no_openbao(self):
        unreachable = openbao_client.OpenBaoError("no BAO_ADDR outside a deploy")
        with mock.patch.object(
            openbao_client, "session_client", side_effect=unreachable
        ):
            self.assertEqual(
                self._run(["web-app-foo", "url"]), "http://minio-central:9000"
            )
            with self.assertRaisesRegex(AnsibleError, "no BAO_ADDR"):
                self._run(["web-app-foo", "secret_key"])


if __name__ == "__main__":
    unittest.main()
