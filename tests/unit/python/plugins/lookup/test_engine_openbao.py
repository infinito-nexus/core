# covers: ansible.cfg plugins/__init__.py plugins/lookup/__init__.py plugins/lookup/engine.py utils/cache/__init__.py utils/cache/base.py utils/cache/errors.py utils/cache/files.py utils/cache/gitignore.py utils/cache/yaml.py utils/manager/__init__.py utils/manager/credential_key.py utils/paths.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/config.py utils/roles/applications/services/__init__.py utils/roles/applications/services/engines.py utils/roles/categories.py utils/roles/custom.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py
from __future__ import annotations

import importlib
import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from utils import openbao_client

plugin_module = importlib.import_module("plugins.lookup.engine")

SECRET = "a/b+c=d"


def _reference(app: str, key: str) -> dict[str, str]:
    return {"openbao": f"kv/platform/{app}#{key}"}


def _applications(engine: str) -> dict:
    svc = plugin_module.ENGINES[engine]["svc"]
    return {
        "web-app-foo": {
            "services": {engine: {"enabled": True, "shared": True}},
            "secrets": {
                "credentials": {f"{engine}_password": _reference("web-app-foo", engine)}
            },
        },
        svc: {
            "services": {engine: {"name": f"{engine}-central"}},
            "secrets": {
                "credentials": {
                    "REDIS_PASSWORD": _reference(svc, "REDIS_PASSWORD"),
                    "api_key": _reference(svc, "api_key"),
                }
            },
        },
    }


class EngineOpenBaoTests(unittest.TestCase):
    def _run(self, engine: str, *want: str):
        applications = _applications(engine)
        lookup = plugin_module.LookupModule()
        lookup._templar = None
        lookup._loader = mock.MagicMock()
        with (
            mock.patch.object(plugin_module, "lookup_loader") as loader,
            mock.patch.object(plugin_module, "entity_name", return_value="foo"),
        ):
            loader.get.return_value = mock.MagicMock(
                run=lambda *_a, **_k: [applications]
            )
            return lookup.run([engine, "web-app-foo", *want], variables={"x": 1})[0]

    def _read(self, engine: str, *want: str):
        store = mock.MagicMock()
        store.read.return_value = SECRET
        with mock.patch.object(openbao_client, "session_client", return_value=store):
            out = self._run(engine, *want)
        return out, [str(call.args[0]) for call in store.read.call_args_list]

    def test_the_shared_redis_password_is_the_secret_it_references(self):
        out, reads = self._read("redis")
        self.assertEqual(out["password"], SECRET)
        self.assertEqual(out["url"], f"redis://default:{SECRET}@redis-central:6379")
        self.assertIn("auth[pass]=a%2Fb%2Bc%3Dd", out["session_path"])
        self.assertEqual(reads, ["kv/platform/svc-db-redis#REDIS_PASSWORD"])

    def test_a_consumer_engine_password_is_the_secret_it_references(self):
        out, reads = self._read("rabbitmq", "url")
        self.assertEqual(out, f"amqp://foo:{SECRET}@rabbitmq-central:5672/foo")
        self.assertEqual(reads, ["kv/platform/web-app-foo#rabbitmq"])

    def test_the_qdrant_key_is_the_secret_it_references(self):
        out, reads = self._read("qdrant", "password")
        self.assertEqual(out, SECRET)
        self.assertEqual(reads, ["kv/platform/svc-db-qdrant#api_key"])

    def test_a_field_beside_the_secret_reads_no_openbao(self):
        unreachable = openbao_client.OpenBaoError("no BAO_ADDR outside a deploy")
        with mock.patch.object(
            openbao_client, "session_client", side_effect=unreachable
        ):
            for engine in ("redis", "rabbitmq", "qdrant"):
                with self.subTest(engine=engine):
                    self.assertEqual(self._run(engine, "host"), f"{engine}-central")
                    with self.assertRaisesRegex(AnsibleError, "no BAO_ADDR"):
                        self._run(engine, "password")
            for engine in ("elasticsearch", "typesense", "qdrant"):
                with self.subTest(engine=engine, want="url"):
                    port = plugin_module.ENGINES[engine]["port"]
                    self.assertEqual(
                        self._run(engine, "url"), f"http://{engine}-central:{port}"
                    )
            for engine in ("rabbitmq", "memcached", "qdrant"):
                with self.subTest(engine=engine, want="session_path"):
                    self.assertEqual(self._run(engine, "session_path"), "")


if __name__ == "__main__":
    unittest.main()
