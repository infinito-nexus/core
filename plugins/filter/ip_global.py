from __future__ import annotations

from utils.networks.address import is_global_ip


class FilterModule:
    def filters(self):
        return {"is_global_ip": is_global_ip}
