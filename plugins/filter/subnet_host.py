from __future__ import annotations

from utils.networks.address import subnet_host


class FilterModule:
    def filters(self):
        return {"subnet_host": subnet_host}
