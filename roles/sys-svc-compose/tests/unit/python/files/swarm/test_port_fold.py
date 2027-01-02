import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any

from utils.cache.yaml import dump_yaml, load_yaml

from . import PROJECT_ROOT


def _load_module() -> ModuleType:
    path = PROJECT_ROOT / "roles/sys-svc-compose/files/python/swarm/port_fold.py"
    spec = importlib.util.spec_from_file_location("swarm_port_fold_mod", str(path))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


FOLD = _load_module()

BOTH_TRANSPORTS = {
    "long": [
        {"target": 53, "published": 53, "protocol": "udp", "mode": "host"},
        {"target": 53, "published": 53, "protocol": "tcp", "mode": "host"},
    ],
    "short": ["53:53/udp", "53:53/tcp"],
    "bound": ["127.0.0.1:53:53/udp", "127.0.0.1:53:53"],
    "picked by docker": ["53/udp", "53/tcp"],
}
CA = {"volumes": ["/ca.crt:/ca.crt:ro"], "environment": {"SSL_CERT_FILE": "/ca.crt"}}


def _run(compose: dict[str, Any], override: dict[str, Any]) -> tuple[dict, dict, str]:
    """
    Args:
        compose: content of the compose file.
        override: content of the CA trust override.

    Returns:
        Both files as the script leaves them and what it printed.
    """
    with tempfile.TemporaryDirectory() as folder:
        paths = [Path(folder) / "compose.yml", Path(folder) / "ca.yml"]
        for path, doc in zip(paths, (compose, override), strict=True):
            dump_yaml(path, doc)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            FOLD.main(["--compose", str(paths[0]), "--override", str(paths[1])])
        left, right = (load_yaml(path) for path in paths)
    return left, right, printed.getvalue()


class TestAPortOverTwoTransportsSurvivesTheMerge(unittest.TestCase):
    def test_the_service_ends_up_in_one_file_with_all_its_ports(self) -> None:
        for form, ports in BOTH_TRANSPORTS.items():
            with self.subTest(form=form):
                compose, override, said = _run(
                    {"services": {"dns": {"image": "dns", "ports": ports}}},
                    {"services": {"dns": CA}},
                )
                self.assertEqual(
                    compose["services"]["dns"], {"image": "dns", "ports": ports} | CA
                )
                self.assertEqual(override["services"], {})
                self.assertIn("dns", said)

    def test_a_service_with_distinct_ports_keeps_its_override(self) -> None:
        services = {
            "web": {"ports": ["80:80", "443:443"]},
            "range": {"ports": ["127.0.0.1:80:8080", "81:8080"]},
            "none": {"image": "worker"},
        }
        before = {"services": services}
        additions = {"services": dict.fromkeys(services, CA)}
        self.assertEqual(_run(before, additions), (before, additions, ""))

    def test_own_values_stay_and_the_override_wins(self) -> None:
        for environment in (
            {"TZ": "UTC", "SSL_CERT_FILE": "/old", "PASSED": None},
            ["TZ=UTC", "SSL_CERT_FILE=/old", "PASSED"],
        ):
            with self.subTest(form=type(environment).__name__):
                service = {
                    "ports": BOTH_TRANSPORTS["long"],
                    "environment": environment,
                    "volumes": ["data:/data"],
                }
                compose, _, _ = _run(
                    {"services": {"dns": service}}, {"services": {"dns": CA}}
                )
                folded = compose["services"]["dns"]
                self.assertEqual(
                    folded["environment"],
                    {"TZ": "UTC", "SSL_CERT_FILE": "/ca.crt", "PASSED": None},
                )
                self.assertEqual(folded["volumes"], ["data:/data", *CA["volumes"]])

    def test_a_second_run_changes_nothing_more(self) -> None:
        override = {"services": {"dns": CA}}
        once, _, _ = _run(
            {"services": {"dns": {"ports": BOTH_TRANSPORTS["long"]}}}, override
        )
        twice, _, _ = _run(once, override)
        self.assertEqual(twice, once)

    def test_a_key_it_cannot_merge_stops_the_deploy(self) -> None:
        with self.assertRaisesRegex(ValueError, "command"):
            _run(
                {"services": {"dns": {"ports": BOTH_TRANSPORTS["long"]}}},
                {"services": {"dns": CA | {"command": ["run"]}}},
            )


if __name__ == "__main__":
    unittest.main()
