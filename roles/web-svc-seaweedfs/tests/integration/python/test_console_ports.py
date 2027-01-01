# covers: roles/web-svc-seaweedfs/** roles/web-app-seaweedfs/** tests/integration/infrastructure/kubernetes/** utils/** group_vars/** plugins/** templates/** roles/**
from __future__ import annotations

import re
import unittest

from tests.integration.infrastructure.kubernetes._render import templated
from tests.integration.infrastructure.kubernetes._translate import _context
from utils.cache.yaml import load_yaml_str
from utils.kubernetes.model import Rights
from utils.kubernetes.policy import close_ports
from utils.kubernetes.render import render as manifests
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

STORE = "web-svc-seaweedfs"
CONSOLE = "web-app-seaweedfs"
CALLED = re.compile(r"proxy_pass http://seaweedfs\.web-svc-seaweedfs\.svc[.\w-]*:(\d+)")


def _store(mode: str) -> dict:
    return load_yaml_str(templated(STORE, ROLE_FILE_TEMPL_COMPOSE, mode))


def _objects() -> dict[str, dict]:
    model = _store("kubernetes")
    close_ports(STORE, model)
    services = {"seaweedfs": {"min_storage": "1GB"}}
    rights = {"seaweedfs": Rights(user="1000:1000")}
    context = _context(STORE, model, services, rights)
    return {
        item["kind"]: item["spec"]
        for item in manifests(model, context).manifests()
        if item["kind"] in ("Service", "NetworkPolicy")
        and item["metadata"]["name"] in ("seaweedfs", "opens-seaweedfs")
    }


class TestConsolePorts(unittest.TestCase):
    def test_the_console_alone_reaches_the_ports_only_it_calls(self) -> None:
        found = _objects()
        nginx = templated(CONSOLE, "templates/nginx.conf.j2", "kubernetes")
        called = {int(port) for port in CALLED.findall(nginx)}
        self.assertTrue(called)
        self.assertLessEqual(
            called, {port["port"] for port in found["Service"]["ports"]}
        )
        reached: dict[str, set[int]] = {}
        for rule in found["NetworkPolicy"]["ingress"]:
            ((expression,),) = [
                source["namespaceSelector"]["matchExpressions"]
                for source in rule["from"]
            ]
            for role in expression["values"]:
                reached.setdefault(role, set()).update(
                    port["port"] for port in rule["ports"]
                )
        self.assertLessEqual(called, reached.pop(CONSOLE))
        self.assertTrue(reached)
        self.assertFalse({role for role, ports in reached.items() if ports & called})

    def test_compose_and_swarm_declare_no_further_port(self) -> None:
        for mode in ("compose", "swarm"):
            with self.subTest(mode):
                self.assertNotIn("expose", _store(mode)["services"]["seaweedfs"])


if __name__ == "__main__":
    unittest.main()
