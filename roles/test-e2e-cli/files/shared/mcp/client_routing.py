import ipaddress
import json
import os
import socket
import sys

CONNECT_TIMEOUT_SECONDS = 5


def attached_subnets(networks):
    """
    Args:
        networks: the engine's ``NetworkSettings.Networks`` mapping.

    Returns:
        The subnets of every network the client holds an address on.
    """
    subnets = []
    for settings in networks.values():
        address = settings.get("IPAddress")
        prefix = settings.get("IPPrefixLen")
        if address and prefix:
            subnets.append(ipaddress.ip_network(f"{address}/{prefix}", strict=False))
    return subnets


def check(client, endpoint, subnets):
    """
    Args:
        client: application id of the client under test.
        endpoint: one {"id", "host", "port"} entry.
        subnets: the client's attached subnets.

    Returns:
        None when the endpoint resolves inside the client's networks and
        accepts a connection, else the reason.
    """
    host, port = endpoint["host"], int(endpoint["port"])
    try:
        resolved = sorted(
            {
                info[4][0]
                for info in socket.getaddrinfo(
                    host, port, socket.AF_INET, socket.SOCK_STREAM
                )
            }
        )
    except socket.gaierror as error:
        return f"{host} does not resolve: {error}"
    # Exception: a name the client cannot reach on a shared network still
    # resolves, because the dns-search suffix completes it into a public FQDN
    # that the wildcard record answers with the ingress address.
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
    try:
        socket.create_connection((resolved[0], port), CONNECT_TIMEOUT_SECONDS).close()
    except OSError as error:
        return (
            f"{host} ({resolved[0]}) resolves but port {port} is unreachable: {error}"
        )
    print(f"[OK] {client} -> {endpoint['id']}: {host} {resolved[0]}:{port}")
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
