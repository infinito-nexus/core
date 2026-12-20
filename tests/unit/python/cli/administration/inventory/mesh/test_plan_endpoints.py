# covers: cli/administration/inventory/mesh/model.py cli/administration/inventory/mesh/plan.py
from __future__ import annotations

import unittest

from cli.administration.inventory.mesh.model import MeshSpec, Topology
from cli.administration.inventory.mesh.plan import plan_mesh

SWARM = MeshSpec(name="swarm", subnet="10.100.0.0/24", listen_port=51820)
IPV6_SWARM = MeshSpec(
    name=SWARM.name,
    subnet=SWARM.subnet,
    listen_port=SWARM.listen_port,
    underlay="ipv6",
)
TOPOLOGY = Topology(
    hub="swarm-mgr-01",
    spokes={"swarm": ("swarm-wrk-01", "swarm-wrk-02")},
)
ROAMING = Topology(
    hub=TOPOLOGY.hub,
    spokes=TOPOLOGY.spokes,
    roaming=frozenset({"swarm-wrk-02"}),
)
STORED_HUB_ENDPOINT = {"swarm-mgr-01": "192.0.2.1"}


class TestStoredEndpoints(unittest.TestCase):
    def test_a_stored_endpoint_survives_a_run_without_one(self):
        mesh = plan_mesh(SWARM, TOPOLOGY, stored_endpoints=STORED_HUB_ENDPOINT)
        self.assertEqual("192.0.2.1", mesh.hub.endpoint)

    def test_an_explicit_endpoint_outranks_the_stored_one(self):
        mesh = plan_mesh(
            SWARM,
            TOPOLOGY,
            endpoints={"swarm-mgr-01": "192.0.2.2"},
            stored_endpoints=STORED_HUB_ENDPOINT,
        )
        self.assertEqual("192.0.2.2", mesh.hub.endpoint)

    def test_a_stored_literal_of_the_former_underlay_falls_back_to_the_hostname(
        self,
    ):
        cases = (
            (IPV6_SWARM, "192.0.2.1"),
            (SWARM, "2001:db8::1"),
        )
        for spec, stored in cases:
            with self.subTest(underlay=spec.underlay, stored=stored):
                mesh = plan_mesh(
                    spec, TOPOLOGY, stored_endpoints={"swarm-mgr-01": stored}
                )
                self.assertEqual("swarm-mgr-01", mesh.hub.endpoint)

    def test_a_stored_endpoint_the_underlay_travels_is_kept(self):
        cases = (
            (IPV6_SWARM, "2001:db8::1"),
            (SWARM, "192.0.2.1"),
            (IPV6_SWARM, "mgr.example.invalid"),
        )
        for spec, stored in cases:
            with self.subTest(underlay=spec.underlay, stored=stored):
                mesh = plan_mesh(
                    spec, TOPOLOGY, stored_endpoints={"swarm-mgr-01": stored}
                )
                self.assertEqual(stored, mesh.hub.endpoint)

    def test_a_host_with_neither_is_dialled_by_name(self):
        mesh = plan_mesh(SWARM, TOPOLOGY, stored_endpoints=STORED_HUB_ENDPOINT)
        self.assertEqual("swarm-wrk-01", mesh.member("swarm-wrk-01").endpoint)

    def test_a_spoke_that_turned_roaming_drops_its_stored_endpoint(self):
        mesh = plan_mesh(
            SWARM,
            ROAMING,
            stored_endpoints={"swarm-wrk-02": "192.0.2.4"},
        )
        self.assertEqual("", mesh.member("swarm-wrk-02").endpoint)
