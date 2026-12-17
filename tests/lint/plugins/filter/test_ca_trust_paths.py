import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml

RUNTIME_SCRIPTS = (
    PROJECT_ROOT / "roles/sys-svc-compose-ca/files/python/compose_ca.py",
    PROJECT_ROOT / "roles/sys-svc-container/files/python/container.py",
)

_CA_TRUST = load_yaml(str(PROJECT_ROOT / "group_vars" / "all" / "02_tls.yml"))[
    "CA_TRUST"
]


class TestRuntimeScriptsCarryNoContainerPath(unittest.TestCase):
    def test_runtime_scripts_carry_no_container_path_literal(self):
        for script in RUNTIME_SCRIPTS:
            content = read_text(str(script))
            for key in ("inject_cert_container", "inject_wrapper_container"):
                self.assertNotIn(
                    _CA_TRUST[key],
                    content,
                    f"{script} hardcodes {_CA_TRUST[key]}; it must take the value "
                    "from env/CLI so group_vars stays the only SPOT",
                )


if __name__ == "__main__":
    unittest.main()
