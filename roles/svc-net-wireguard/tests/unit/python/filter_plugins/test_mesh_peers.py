import importlib.util
import unittest

from utils.networks.mesh import (
    awaited_keys,
    dialled_addresses,
    dialled_endpoints,
    dialled_peers,
    endpoint_literal,
    handshaken,
    ipv6_addresses,
    listens,
    pins,
    pmtu_targets,
    tunnel_overhead,
    underlay,
    underlay_ipv6,
    unpinned,
)
from utils.networks.mesh_overlay import (
    chain_name,
    forwarded,
    interface_addresses,
    mtu_probe,
    overlay_of,
    readdressed,
    tunnel_addresses,
)

from . import PROJECT_ROOT

PLUGIN = (
    PROJECT_ROOT / "roles" / "svc-net-wireguard" / "filter_plugins" / "mesh_peers.py"
)


def _filters() -> dict:
    spec = importlib.util.spec_from_file_location("mesh_peers_plugin", PLUGIN)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.FilterModule().filters()


class TestMeshPeersFilters(unittest.TestCase):
    def test_the_filters_are_the_mesh_spot_functions(self):
        self.assertEqual(
            {
                "mesh_addresses": interface_addresses,
                "mesh_awaited_keys": awaited_keys,
                "mesh_chain": chain_name,
                "mesh_dialled_addresses": dialled_addresses,
                "mesh_dialled_endpoints": dialled_endpoints,
                "mesh_dialled_peers": dialled_peers,
                "mesh_endpoint": endpoint_literal,
                "mesh_forwarded": forwarded,
                "mesh_handshaken": handshaken,
                "mesh_ipv6_addresses": ipv6_addresses,
                "mesh_listens": listens,
                "mesh_mtu_probe": mtu_probe,
                "mesh_overlay": overlay_of,
                "mesh_pins": pins,
                "mesh_pmtu_targets": pmtu_targets,
                "mesh_readdressed": readdressed,
                "mesh_tunnel_addresses": tunnel_addresses,
                "mesh_tunnel_overhead": tunnel_overhead,
                "mesh_underlay": underlay,
                "mesh_underlay_ipv6": underlay_ipv6,
                "mesh_unpinned": unpinned,
            },
            _filters(),
        )
