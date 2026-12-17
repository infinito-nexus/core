import unittest

from plugins.filter.ca_trust_paths import ca_cert_host
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml

_CA_TRUST = load_yaml(str(PROJECT_ROOT / "group_vars" / "all" / "02_tls.yml"))[
    "CA_TRUST"
]


class TestCaTrustPaths(unittest.TestCase):
    def test_host_path_derives_from_software_domain(self):
        self.assertEqual(
            ca_cert_host("infinito.nexus"), "/etc/infinito.nexus/ca/root-ca.crt"
        )
        self.assertEqual(ca_cert_host("example.org"), "/etc/example.org/ca/root-ca.crt")

    def test_group_vars_spot_holds_plain_container_paths(self):
        for key in ("inject_cert_container", "inject_wrapper_container"):
            value = _CA_TRUST[key]
            self.assertIsInstance(value, str)
            self.assertTrue(value.startswith("/"), f"{key} must be an absolute path")
            self.assertNotIn("{{", value, f"{key} must be a plain string")

    def test_env_handler_exports_the_host_spot(self):
        from utils.env.context import BuildContext, EnvBuilder
        from utils.env.handlers.infinito.ca import cert_host as handler

        eb = EnvBuilder()
        handler.apply(
            eb,
            BuildContext(
                static={},
                static_comments={},
                repo_root=PROJECT_ROOT,
                on_gha=False,
                on_act=False,
            ),
        )
        self.assertEqual(
            eb.values["INFINITO_CA_CERT_HOST"], ca_cert_host("infinito.nexus")
        )


if __name__ == "__main__":
    unittest.main()
