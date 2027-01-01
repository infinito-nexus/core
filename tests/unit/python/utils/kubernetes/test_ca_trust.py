# covers: utils/kubernetes/** roles/sys-svc-compose-ca/files/python/compose_ca.py group_vars/all/02_tls.yml
import base64
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.kubernetes.compose import merge
from utils.kubernetes.model import Context, WrittenFile
from utils.kubernetes.render import render

CA_TRUST = load_yaml(str(PROJECT_ROOT / "group_vars/all/02_tls.yml"))["CA_TRUST"]
WRAPPER_HOST = "/usr/local/bin/ca-trust-wrapper"


def _inject_script():
    path = PROJECT_ROOT / "roles/sys-svc-compose-ca/files/python/compose_ca.py"
    spec = importlib.util.spec_from_file_location("compose_ca_for_kubernetes", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestCaTrustWithoutEngine(unittest.TestCase):
    def setUp(self):
        self.script = _inject_script()
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.ca_host = Path(scratch.name) / "root-ca.crt"
        self.bundle_host = Path(scratch.name) / "ca-bundle.crt"
        self.ca_host.write_bytes(b"root\n")
        self.bundle_host.write_bytes(b"root\npublic\n")
        self.files = {
            str(self.ca_host): b"root\n",
            str(self.bundle_host): b"root\npublic\n",
            WRAPPER_HOST: b"#!/bin/sh\n",
        }
        self.model = {
            "services": {
                "app": {
                    "image": "app:1",
                    "user": "10:20",
                    "cpus": 1,
                    "mem_limit": "1g",
                    "mem_reservation": "512m",
                }
            }
        }

    def override(self):
        with patch.object(self.script, "run") as engine:
            document = self.script.render_override(
                self.model["services"],
                {},
                cwd=self.ca_host.parent,
                env={},
                ca_host=str(self.ca_host),
                wrapper_host=WRAPPER_HOST,
                ca_container=CA_TRUST["inject_cert_container"],
                wrapper_container=CA_TRUST["inject_wrapper_container"],
                trust_name="infinito.test",
                wrap=False,
            )
        engine.assert_not_called()
        return document

    def test_the_override_renders_into_secrets_and_environment(self):
        rendered = render(
            merge(self.model, self.override()),
            Context(
                "web-app-demo",
                {},
                lambda path: {"": WrittenFile(self.files[path], path == WRAPPER_HOST)},
                512,
                60,
                "svc-entry",
                (),
                {},
            ),
        )
        deployment = next(
            item for item in rendered.manifests() if item["kind"] == "Deployment"
        )
        container = deployment["spec"]["template"]["spec"]["containers"][0]
        mounted = {mount["mountPath"] for mount in container["volumeMounts"]}
        bundle = str(
            Path(CA_TRUST["inject_cert_container"]).parent / self.bundle_host.name
        )
        self.assertLessEqual(
            {
                CA_TRUST["inject_cert_container"],
                CA_TRUST["inject_wrapper_container"],
                bundle,
            },
            mounted,
        )
        self.assertTrue(
            all(mount["readOnly"] for mount in container["volumeMounts"]),
        )
        secrets = {
            item["metadata"]["name"]
            for item in rendered.manifests()
            if item["kind"] == "Secret"
        }
        self.assertLessEqual(
            {
                volume["secret"]["secretName"]
                for volume in deployment["spec"]["template"]["spec"]["volumes"]
            },
            secrets,
        )
        self.assertNotIn("command", container)
        environment = next(
            item
            for item in rendered.manifests()
            if item["kind"] == "Secret"
            and item["metadata"]["name"].startswith("app-env-")
        )
        self.assertEqual(
            base64.b64decode(environment["data"]["SSL_CERT_FILE"]).decode(), bundle
        )
