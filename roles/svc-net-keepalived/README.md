# Keepalived

## Description

[Keepalived](https://www.keepalived.org/) lets several servers share one IP address with the Virtual Router Redundancy Protocol (VRRP).
One server holds the address, and another one takes it when the first stops.

## Overview

The role gives a group of own servers one address in front.
Each server runs its own reverse proxy, and keepalived asks that proxy for its health every two seconds.
The address stays on a server whose proxy answers and leaves one whose proxy does not.

The role is off unless the inventory puts a host into the group `svc-net-keepalived`.
It serves Compose servers, each with an inventory of its own, and refuses a swarm.

The operator page [shared-address.md](../../docs/administration/shared-address.md) shows the setup, the settings, the switch test and the way back.

## Features

- **Fast switch:** Another server takes the address about three seconds after the holder stops, and at once after a clean stop.
- **Health from the proxy:** A server that answers pings but whose proxy hangs gets no traffic.
- **No jump back:** A repaired server waits until the current holder stops.
- **Real visitor address:** The proxy drops the known address headers a visitor sends, and believes `X-Forwarded-For` only from the proxies in `networks.shared.trusted_proxies`.
- **Members only:** With two or more members a server listens to the others alone, and only inside the network segment.
- **Clean removal:** The next full deploy takes the address and every file of the role off a host that left the group.

## Developer Notes

- The settings live in [networks.yml](meta/networks.yml) and ship empty, so a host without them fails the deploy with a message.
- The role sets `net.ipv4.ip_nonlocal_bind`, so a service bound to the shared address also starts on a server that waits for it.
- The tests in [test_shared_address.py](tests/integration/python/test_shared_address.py) run the role's own tasks in network namespaces. They need root, `keepalived`, `nginx` and the headers-more module, and skip without them.

## Further Resources

- [keepalived.conf synopsis](https://keepalived.readthedocs.io/en/latest/configuration_synopsis.html)
- [RFC 3768, Virtual Router Redundancy Protocol](https://www.rfc-editor.org/rfc/rfc3768)
