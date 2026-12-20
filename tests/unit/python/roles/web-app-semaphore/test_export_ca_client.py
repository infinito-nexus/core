from __future__ import annotations

import copy
import importlib.util
import unittest
import unittest.mock as mock

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

APPLICATION_ID = "web-app-semaphore"
ISSUER = "web-app-keycloak"
ONION = "semaphore.s7qfy3frd2tytyza36c6xs3b573qjz4hbkb7g5hc5ejdoggjum22enqd.onion"
SERVICES = PROJECT_ROOT / "roles" / APPLICATION_ID / ROLE_FILE_META_SERVICES


def _load_lookup():
    spec = importlib.util.spec_from_file_location(
        "semaphore_export_ca_injected",
        str(PROJECT_ROOT / "plugins/lookup/ca_injected.py"),
    )
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def tor_injection(services):
    """
    Args:
        services: the role's meta/services.yml mapping.

    Returns:
        What ``ca_injected`` answers for Semaphore on a self-signed Tor deploy:
        its own domain and the issuer are onion hosts served without TLS, while
        the export runner still PUTs the archive to the HTTPS S3 origin of
        ``web-svc-seaweedfs``.
    """
    module = _load_lookup()

    def fake_get(name, **_kwargs):
        def run(args, variables=None):
            if name == "config":
                return [services]
            if name == "domains":
                return [{APPLICATION_ID: ONION}]
            return [False if args[1] == "enabled" else "self_signed"]

        return mock.Mock(run=run)

    plugin = module.LookupModule()
    plugin._loader = None
    plugin._templar = None
    with (
        mock.patch.object(module.lookup_loader, "get", side_effect=fake_get),
        mock.patch.object(module, "issuer_applications", return_value=(ISSUER,)),
    ):
        return plugin.run([APPLICATION_ID], variables={"TLS_MODE": "self_signed"})[0]


class TestExportCaClient(unittest.TestCase):
    def setUp(self):
        self.services = load_yaml_any(str(SERVICES))

    def test_the_export_runner_gets_the_ca_on_a_tor_deploy(self):
        self.assertIs(tor_injection(self.services), True)

    def test_negative_control_without_ca_client_the_s3_handshake_is_unverifiable(
        self,
    ):
        planted = copy.deepcopy(self.services)
        for service in planted.values():
            if isinstance(service, dict):
                service.pop("ca_client", None)
        self.assertIs(tor_injection(planted), False)


if __name__ == "__main__":
    unittest.main()
