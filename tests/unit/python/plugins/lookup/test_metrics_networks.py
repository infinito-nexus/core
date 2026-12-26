# covers: ansible.cfg plugins/lookup/** utils/**
"""The network lookups hand the reader of metrics to the renderers."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from typing import Any, ClassVar

from plugins.lookup.compose_external_networks import LookupModule as ExternalNetworks
from plugins.lookup.compose_networks import LookupModule as ComposeNetworks
from plugins.lookup.container_networks import LookupModule as ContainerNetworks
from utils.cache.yaml import load_yaml_str
from utils.networks.kubernetes import PROVIDER, READER
from utils.networks.metrics import SCRAPE_TEMPLATE

READS = "web-app-reader"
SERVES = "web-app-serves"
ROLES = (READS, SERVES)
METRICS = "services.prometheus.native_metrics"
CONFIG = {
    (SERVES, "services.prometheus.enabled"): True,
    (SERVES, f"{METRICS}.enabled"): True,
    (SERVES, f"{METRICS}.port"): 9000,
}
REGISTRY = {
    "prometheus": {
        "role": READS,
        "entity_name": "reader",
        "overlay": {"modes": ["compose", "swarm"], "topology": "shared_net"},
    }
}


class _Templar:
    available_variables: ClassVar[dict] = {}

    def template(self, value, **_):
        return value


def _run(module, application_id: str, mode: str, here=ROLES, **options) -> Any:
    """
    Args:
        module: the lookup to run.
        application_id: the role it runs for.
        mode: the deployment mode.
        here: the roles of this host; the inventory deploys both of them.
        options: the options of the lookup.

    Returns:
        What the lookup returns.
    """
    lookup = module()
    lookup._templar = _Templar()
    lookup._loader = mock.MagicMock()
    answers = {
        "applications": lambda *_a, **_k: [{role: {} for role in ROLES}],
        "config": lambda query, **_k: [CONFIG.get((query[0], query[1]), query[2])],
    }
    with (
        tempfile.TemporaryDirectory() as scratch,
        mock.patch("utils.networks.lookup_context.ROLES_DIR", Path(scratch)),
        mock.patch(
            "utils.networks.lookup_context.build_service_registry_from_applications",
            return_value=REGISTRY,
        ),
        mock.patch("utils.networks.lookup_context.lookup_loader") as loader,
    ):
        job = Path(scratch) / SERVES / SCRAPE_TEMPLATE
        job.parent.mkdir(parents=True)
        job.touch()
        loader.get.side_effect = lambda name, **_: mock.MagicMock(
            run=answers.get(name, lambda *_a, **_k: [""])
        )
        return lookup.run(
            [],
            variables={
                "application_id": application_id,
                "DEPLOYMENT_MODE": mode,
                "groups": {role: ["n1"] for role in ROLES},
                "group_names": list(here),
            },
            **options,
        )[0]


def _networks(rendered: str) -> dict[str, Any]:
    return load_yaml_str(rendered)["networks"]


class TestTheReader(unittest.TestCase):
    def test_its_compose_file_knows_the_network_it_reads(self) -> None:
        for mode in ("compose", "swarm"):
            with self.subTest(mode):
                networks = _networks(_run(ComposeNetworks, READS, mode))
                self.assertEqual({"external": True}, networks["serves"])
                self.assertIn(SERVES, _run(ExternalNetworks, READS, mode))
        networks = _networks(_run(ComposeNetworks, READS, "kubernetes"))
        self.assertEqual({PROVIDER: True}, networks[SERVES])

    def test_only_the_service_that_asks_joins(self) -> None:
        for options, joins in (({}, False), ({"metrics": True}, True)):
            with self.subTest(options):
                rendered = _run(ContainerNetworks, READS, "compose", **options)
                self.assertEqual(joins, "serves" in _networks(rendered))


class TestTheRoleThatIsRead(unittest.TestCase):
    def test_kubernetes_names_its_reader(self) -> None:
        networks = _networks(_run(ComposeNetworks, SERVES, "kubernetes"))
        self.assertEqual(
            {READER: {"role": READS, "service": "serves", "port": 9000}},
            networks["default"],
        )

    def test_a_reader_on_another_host_reads_nothing(self) -> None:
        networks = _networks(_run(ComposeNetworks, SERVES, "kubernetes", (SERVES,)))
        self.assertEqual({"default": {}}, networks)
        networks = _networks(_run(ComposeNetworks, READS, "compose", (READS,)))
        self.assertNotIn("serves", networks)


if __name__ == "__main__":
    unittest.main()
