from __future__ import annotations

from typing import Any

from utils.kubernetes.servers import closed_before, server_addresses, unheard_servers


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "kubernetes_closed_before": closed_before,
            "kubernetes_server_addresses": server_addresses,
            "kubernetes_unheard_servers": unheard_servers,
        }
