# covers: utils/networks/** utils/roles/mapping.py tests/unit/python/utils/networks/_render_helpers.py
"""The provider of ``prometheus`` joins the network of every role it reads."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from utils.cache.yaml import load_yaml_str
from utils.networks.attachments import _compute_attachments
from utils.networks.kubernetes import PROVIDER, READER
from utils.networks.metrics import (
    NATIVE_METRICS,
    SCRAPE_TEMPLATE,
    Reader,
    reader_of,
    scraped_roles,
)
from utils.networks.render import (
    compute_external_network_roles,
    render_compose_networks,
    render_container_networks,
)
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from ._render_helpers import _const_lookup_database, _entity_name, _role_lookup_config

READS = "web-app-reader"
SERVES = "web-app-serves"
USES = "services.prometheus.enabled"
FLAG = f"services.prometheus.{NATIVE_METRICS}"
REGISTRY = {
    "prometheus": {
        "role": READS,
        "entity_name": "reader",
        "overlay": {"modes": ["compose", "swarm"], "topology": "shared_net"},
    }
}
STACK = ("compose", "swarm")
MODES = (*STACK, "kubernetes")


class _Roles(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.roles_dir = Path(scratch.name)
        self.config: dict[str, dict[str, object]] = {}

    def serve(self, role: str = SERVES, template: bool = True, **settings) -> None:
        self.config[role] = {
            USES: True,
            f"{FLAG}.enabled": True,
            f"{FLAG}.port": 9000,
        }
        self.config[role].update(settings)
        if template:
            path = self.roles_dir / role / SCRAPE_TEMPLATE
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")

    def scraped(self, mode: str, reader: str = READS, roles=(READS, SERVES)):
        return scraped_roles(REGISTRY, reader, mode, roles, self.lookup, self.roles_dir)

    def reader(self, mode: str, role: str = SERVES, roles=(READS, SERVES)):
        return reader_of(REGISTRY, role, mode, roles, self.lookup, self.roles_dir)

    def lookup(self, app, path, default):
        return _role_lookup_config(self.config)(app, path, default)


class TestWhoReadsWhom(_Roles):
    def test_both_ends_agree_in_every_mode(self) -> None:
        self.serve()
        for mode in MODES:
            with self.subTest(mode):
                self.assertEqual((SERVES,), self.scraped(mode))
                self.assertEqual(Reader(READS, "serves", 9000), self.reader(mode))

    def test_only_the_provider_of_prometheus_reads(self) -> None:
        self.serve()
        self.serve("web-app-other")
        roles = (READS, SERVES, "web-app-other")
        self.assertEqual((), self.scraped("compose", "web-app-other", roles))
        self.assertIsNone(self.reader("compose", READS, roles))

    def test_a_role_that_serves_nothing_is_not_read(self) -> None:
        for name, settings in {
            "switched off": {f"{FLAG}.enabled": False},
            "no scrape job": {"template": False},
        }.items():
            with self.subTest(name):
                self.serve(f"web-app-{name.split()[0]}", **settings)
                role = f"web-app-{name.split()[0]}"
                self.assertEqual((), self.scraped("compose", roles=(READS, role)))
                self.assertIsNone(self.reader("compose", role, (READS, role)))

    def test_a_role_that_is_not_deployed_is_not_joined(self) -> None:
        self.serve()
        self.assertEqual((), self.scraped("compose", roles=(READS,)))
        self.assertIsNone(self.reader("compose", roles=(SERVES,)))

    def test_kubernetes_closes_the_port_of_a_role_without_prometheus(self) -> None:
        self.serve(**{USES: False})
        self.assertEqual((), self.scraped("kubernetes"))
        self.assertIsNone(self.reader("kubernetes"))
        for mode in STACK:
            with self.subTest(mode):
                self.assertEqual((SERVES,), self.scraped(mode))

    def test_swarm_leaves_out_a_role_on_a_node_local_network(self) -> None:
        self.serve(**{"networks.local.force_bridge": True})
        self.assertEqual((), self.scraped("swarm"))
        self.assertEqual((SERVES,), self.scraped("compose"))

    def test_swarm_leaves_out_a_role_pinned_to_compose(self) -> None:
        self.serve()
        pinned = self.roles_dir / SERVES / ROLE_FILE_VARS_MAIN
        pinned.parent.mkdir(parents=True)
        pinned.write_text("compose_mode_force: compose\n")
        self.assertEqual((), self.scraped("swarm"))
        self.assertEqual((SERVES,), self.scraped("compose"))

    def test_the_role_names_the_service_that_answers(self) -> None:
        self.serve(**{f"{FLAG}.service_key": "synapse"})
        self.assertEqual(Reader(READS, "synapse", 9000), self.reader("kubernetes"))

    def test_metrics_without_a_port_fail(self) -> None:
        self.serve(**{f"{FLAG}.port": ""})
        with self.assertRaisesRegex(ValueError, f"{SERVES}.*port is no port"):
            self.reader("kubernetes")


class TestTheNetworksOfTheReader(unittest.TestCase):
    def arguments(self, mode: str) -> dict:
        return {
            "application_id": READS,
            "deployment_mode": mode,
            "registry": REGISTRY,
            "lookup_config": _role_lookup_config({}),
            "lookup_database": _const_lookup_database(),
            "scraped": (SERVES,),
        }

    def test_the_network_of_a_role_it_reads_is_external(self) -> None:
        for mode in STACK:
            with self.subTest(mode):
                arguments = self.arguments(mode)
                networks = load_yaml_str(
                    render_compose_networks(entity_name=_entity_name, **arguments)
                )["networks"]
                self.assertEqual({"external": True}, networks["serves"])
                self.assertEqual(
                    [READS, SERVES], compute_external_network_roles(**arguments)
                )

    def test_kubernetes_names_the_namespace_it_reads(self) -> None:
        networks = load_yaml_str(
            render_compose_networks(
                entity_name=_entity_name, **self.arguments("kubernetes")
            )
        )["networks"]
        self.assertEqual({PROVIDER: True}, networks[SERVES])

    def test_only_the_service_that_reads_joins(self) -> None:
        for mode, network in (
            *((mode, "serves") for mode in STACK),
            (MODES[-1], SERVES),
        ):
            with self.subTest(mode):
                arguments = {"entity_name": _entity_name, **self.arguments(mode)}
                other, reads = (
                    load_yaml_str(
                        render_container_networks(**{**arguments, "scraped": scraped})
                    )
                    for scraped in ((), (SERVES,))
                )
                self.assertNotIn(network, other["networks"])
                self.assertIn(network, reads["networks"])

    def test_a_role_it_already_joins_stays_one_network(self) -> None:
        shares = {
            **REGISTRY["prometheus"],
            "role": SERVES,
            "entity_name": "serves",
            "overlay": {
                **REGISTRY["prometheus"]["overlay"],
                "consumer": {"key": "serves"},
            },
        }
        arguments = self.arguments("compose") | {
            "registry": {**REGISTRY, "serves": shares},
            "lookup_config": _role_lookup_config(
                {}, **{"services.serves.enabled": True, "services.serves.shared": True}
            ),
        }
        attachments, _aliases = _compute_attachments(**arguments)
        self.assertEqual(1, [joined["role"] for joined in attachments].count(SERVES))


class TestTheRoleThatIsRead(unittest.TestCase):
    ARGUMENTS: ClassVar[dict] = {
        "application_id": SERVES,
        "registry": {},
        "entity_name": _entity_name,
        "lookup_config": _role_lookup_config({}),
        "lookup_database": _const_lookup_database(),
    }

    def test_kubernetes_marks_who_reads_which_port(self) -> None:
        reader = Reader(READS, "serves", 9000)
        rendered = render_compose_networks(
            **self.ARGUMENTS, deployment_mode="kubernetes", reader=reader
        )
        self.assertEqual(
            {"default": {READER: {"role": READS, "service": "serves", "port": 9000}}},
            load_yaml_str(rendered)["networks"],
        )

    def test_a_service_key_stays_one_value_of_the_mark(self) -> None:
        service = 'web, port: 1}, x-consumers: ["everyone"'
        rendered = render_compose_networks(
            **self.ARGUMENTS,
            deployment_mode="kubernetes",
            reader=Reader(READS, service, 9000),
        )
        self.assertEqual(
            {"default": {READER: {"role": READS, "service": service, "port": 9000}}},
            load_yaml_str(rendered)["networks"],
        )

    def test_the_stack_modes_carry_no_mark(self) -> None:
        for mode in STACK:
            with self.subTest(mode):
                arguments = {**self.ARGUMENTS, "deployment_mode": mode}
                self.assertEqual(
                    render_compose_networks(**arguments),
                    render_compose_networks(
                        **arguments, reader=Reader(READS, "serves", 9000)
                    ),
                )


if __name__ == "__main__":
    unittest.main()
