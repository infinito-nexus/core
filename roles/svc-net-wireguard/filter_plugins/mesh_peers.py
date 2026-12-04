from __future__ import annotations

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


class FilterModule:
    def filters(self):
        return {
            "mesh_awaited_keys": awaited_keys,
            "mesh_dialled_addresses": dialled_addresses,
            "mesh_dialled_endpoints": dialled_endpoints,
            "mesh_dialled_peers": dialled_peers,
            "mesh_endpoint": endpoint_literal,
            "mesh_handshaken": handshaken,
            "mesh_ipv6_addresses": ipv6_addresses,
            "mesh_listens": listens,
            "mesh_pins": pins,
            "mesh_pmtu_targets": pmtu_targets,
            "mesh_tunnel_overhead": tunnel_overhead,
            "mesh_underlay": underlay,
            "mesh_underlay_ipv6": underlay_ipv6,
            "mesh_unpinned": unpinned,
        }
