from __future__ import annotations

import ipaddress


class ProxyRules:
    """
    Args:
        config: the text of the squid configuration.
    """

    def __init__(self, config: str) -> None:
        lines = [line.split() for line in config.splitlines()]
        self.lists = {
            words[1]: (words[2], words[3:]) for words in lines if words[0] == "acl"
        }
        self.rules = [words[1:] for words in lines if words[0] == "http_access"]

    def _matches(self, condition: str, host: str, port: int) -> bool:
        if condition.startswith("!"):
            return not self._matches(condition[1:], host, port)
        if condition == "all":
            return True
        kind, values = self.lists[condition]
        if kind == "dstdomain":
            return host in values
        if kind == "port":
            return str(port) in values
        if kind != "dst":
            raise ValueError(f"{condition} is of the unknown kind {kind}")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return False
        return any(address in ipaddress.ip_network(value) for value in values)

    def lets_through(self, host: str, port: int) -> bool:
        """
        Args:
            host: the name or the address a job asks for.
            port: the port a job asks for.

        Returns:
            The verdict of the first rule whose conditions all hold.
        """
        return next(
            verdict == "allow"
            for verdict, *conditions in self.rules
            if all(self._matches(condition, host, port) for condition in conditions)
        )
