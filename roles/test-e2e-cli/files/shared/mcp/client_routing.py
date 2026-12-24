import ipaddress
import json
import os
import socket
import sys

CONNECT_TIMEOUT_SECONDS = 5
ADDRESS_KEYS = (
    ("IPAddress", "IPPrefixLen"),
    ("GlobalIPv6Address", "GlobalIPv6PrefixLen"),
)


def attached_subnets(networks):
    """
    Args:
        networks: the engine's ``NetworkSettings.Networks`` mapping.

    Returns:
        The IPv4 and IPv6 subnets of every network the client holds an
        address on.
    """
    subnets = []
    for settings in networks.values():
        for address_key, prefix_key in ADDRESS_KEYS:
            address = settings.get(address_key)
            prefix = settings.get(prefix_key)
            if address and prefix:
                subnets.append(
                    ipaddress.ip_network(f"{address}/{prefix}", strict=False)
                )
    return subnets


def check(client, endpoint, subnets):
    """
    Args:
        client: application id of the client under test.
        endpoint: one {"id", "host", "port"} entry.
        subnets: the client's attached subnets.

    Returns:
        None when the endpoint resolves inside the client's networks and
        every address of a family the client holds accepts a connection,
        else the reason.
    """
    host, port = endpoint["host"], int(endpoint["port"])
    try:
        resolved = sorted(
            {
                info[4][0]
                for info in socket.getaddrinfo(
                    host,
                    port,
                    type=socket.SOCK_STREAM,
                    flags=socket.AI_ADDRCONFIG,
                )
            }
        )
    except socket.gaierror as error:
        return f"{host} does not resolve: {error}"
    outside = [
        address
        for address in resolved
        if not any(ipaddress.ip_address(address) in subnet for subnet in subnets)
    ]
    if outside:
        return (
            f"REJECTED {host} resolves to {', '.join(outside)}, outside every "
            f"network the client is attached to; the name fell through to the "
            f"dns-search wildcard instead of the provider's network"
        )
    for address in resolved:
        try:
            socket.create_connection((address, port), CONNECT_TIMEOUT_SECONDS).close()
        except OSError as error:
            return (
                f"{host} ({address}) resolves but port {port} is unreachable: {error}"
            )
    print(
        f"[OK] {client} -> {endpoint['id']}: {host} {', '.join(resolved)} port {port}"
    )
    return None


def main():
    client = os.environ["MCP_CLIENT_ID"]
    subnets = attached_subnets(json.loads(os.environ["MCP_CLIENT_NETWORKS"]))
    failures = []
    for endpoint in json.loads(os.environ["MCP_CLIENT_ENDPOINTS"]):
        reason = check(client, endpoint, subnets)
        if reason is not None:
            failures.append(
                f"[FAIL] client {client} -> provider {endpoint['id']}: {reason}"
            )
    for line in failures:
        print(line, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
