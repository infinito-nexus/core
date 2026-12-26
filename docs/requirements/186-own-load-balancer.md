# 186 - Own Load Balancer

Status: proposal.

## User Story

As an operator with my own servers, I want one address in front of them that moves to a healthy server on its own, so that the stop of one server does not take every app offline.

## Background

DNS points at one address, and that address belongs to one server.
When that server stops, every app is gone, although the other servers still run.

### Today (`33be668b9f`)

- `svc-prx-openresty` answers on ports 80 and 443. In Compose it uses the host network. In a swarm it is one task with `node.role == manager` that publishes both ports in host mode, so a worker never answers on them.
- Swarm spreads traffic between its nodes for ports in ingress mode. The two ports of the proxy are not among them.
- A swarm can have several managers, but the deploy places the proxy on the first one and writes the vhosts below `/etc/nginx` of that host only.
- No role brings a shared address, VRRP or HAProxy.

## Comparison

| | Shared address (VRRP, keepalived) | HAProxy on two small servers | Several addresses in DNS |
|---|---|---|---|
| **What fails over** | The address moves to another server when the holder, its network or its proxy stops. | HAProxy stops sending visitors to a server whose check fails. The loss of one HAProxy server is covered by DNS with both addresses, as in the next column. | Nothing moves. The visitor's program tries the next address of the name. |
| **How fast** | About 3 s for a dead server, 4 to 6 s for a hanging proxy, under 1 s for a clean stop. Measured, see [Measured](#measured). | About 6 s for a server behind it: a [check every 2 s, down after 3 failures](https://www.haproxy.com/documentation/haproxy-configuration-tutorials/reliability/health-checks/) by default. | A program that follows [RFC 8305](https://www.rfc-editor.org/rfc/rfc8305.html) starts the next address after 250 ms. Others wait for their own timeout or give up. A server that accepts connections and then hangs is not noticed. Removing its record works only after the record has expired. |
| **Needs from the network** | All servers in one segment, IP protocol 112 between them, and a network that lets a server announce the address itself. | Two more servers with their own public addresses that reach all others. | One public address for each server. |
| **Costs** | One more IPv4 address. No more servers, no licence fee. | Two more servers to pay, update and watch. No licence fee. | Nothing beyond the addresses. |
| **Visitor's address** | Unchanged, the visitor connects to the proxy directly. | HAProxy must end TLS and send `X-Forwarded-For`, or the proxy must learn the PROXY protocol. | Unchanged. |
| **Does not work** | In networks that route every packet through the provider, as many cloud networks do. In a private network of Hetzner Cloud the servers [are connected via a gateway](https://docs.hetzner.com/networking/networks/faq/), and its FAQ calls moving an alias address by API not suitable for failover. Also not between two locations. | Where the two extra servers share the power or the network of the others. | For programs that try only the first address, and wherever a fast switch must be certain. |

### Recommendation

- **Own hardware: the shared address.** This change builds it for Compose servers. It needs no more machines, it covers the server and its proxy, and the visitor's address stays as it is.
- **Rented servers: HAProxy on two small servers, with both addresses in DNS.** It needs nothing from the provider's network beyond normal addresses. This change does not build it.

## Decisions

The agent that wrote this proposal took these decisions on 2026-12-24.
None of them comes from the owner or an operator, and each can be changed in review.

1. The role is `svc-net-keepalived`. A host carries it only when the inventory puts the host into that group.
2. The settings live in `networks.shared` of the role and ship empty. A host with settings that do not fit fails the deploy before the role changes anything. The health check runs `/usr/bin/curl`, which the role installs where it is missing. With several members `networks.internet.ip4` has to be the shared address too.
3. The order of `members` decides who takes a free address. A repaired server does not take the address back (`nopreempt`), because each move breaks open connections.
4. Members talk to each other by unicast, so the setup does not depend on multicast in the switch.
5. Health is an answer of the real proxy on a name of its own, asked over the loopback address every 2 s. Two failures give the address up, two successes make the server a candidate again.
6. With the role, the proxy drops the 27 headers that common proxies, content delivery networks and frameworks use for the visitor. A new kind of header has to be added to [nginx.conf.j2](../../roles/svc-net-keepalived/templates/nginx.conf.j2). `networks.shared.trusted_proxies` names the proxies whose `X-Forwarded-For` counts. This setting sits in the new role, because the header rule is active only with it. `svc-prx-openresty` stays unchanged.
7. `net.ipv4.ip_nonlocal_bind` is set, because public ports are bound to `networks.internet.ip4`, which is the shared address also on a server that waits for it.
8. The role starts before the shared services are preloaded, because the preload asks vhosts by their public names.
9. A full deploy of a host that left the group removes the address. A deploy with `--id` or `--skip-cleanup` does not, like every other decommission.
10. The role refuses a swarm by name, with a message of its own. Only the first manager has the vhosts, so no other server could answer on the address. Support needs the proxy and its vhosts on every manager, which is a change to the proxy and to how a deploy writes vhosts.
11. Each server has an inventory of its own, because a deploy writes the vhosts on one proxy only. The role refuses a second host in its group.
12. A member accepts VRRP only from the addresses in `members` and only when no router lies between (TTL 255). The holder sends its own messages on time also while it rejects others (`lower_prio_no_advert`), because without that setting rejected messages alone move the address. A list with a single member names nobody to compare a sender with, so this protection starts with the second one.
13. The proxy gives a visitor 10 s to send the request headers (`client_header_timeout`), so that a connection without a finished request does not keep its place in the proxy.
14. The package keepalived stays out of the package batch. The batch follows the removal step, which every host runs, and would install it everywhere.
15. After keepalived has loaded its settings, the deploy stops on a server that does not hold the address. The apps are called by their public names, so the deploy would otherwise change the apps of the server that holds it. A server with a broken proxy never holds the address and stops there too. The role therefore runs in every deploy of a member, also in one with `--id` for a single app. The last stage checks once more and ends the deploy with an error when the address has moved while it ran. That happens when keepalived still runs on another member and the proxy restarts.
16. Every deploy makes keepalived load its configuration again, also an unchanged one. So the next deploy repairs one that stopped half way. When the proxy cannot load its new rules, the role puts the old ones back and stops the deploy. The role keeps a copy of the rules the proxy loaded last, so the next deploy also finishes one that was cut off before the reload.
17. After a certificate renewal the proxy reloads instead of restarting. A restart every two days could take longer than the two failed checks of decision 5, and the address would move without a fault.

## Limits

- The role moves an address. It copies no database, no file and no session. Compose servers each show their own data.
- No swarm, see decision 10. There the stop of the first manager still takes every app offline.
- A deploy of a member needs a maintenance window, because the server must hold the address while its apps are called by their public names.
- When a broken network hides two working servers from each other, both hold the address until they see each other again. The first one in `members` then keeps it.
- An overloaded proxy counts as a broken one, so the address moves away from it.
- IPv4 only, one shared address for each server.
- VRRP does not prove who sent a message, so the segment must be trusted.

## Measured

Ten rounds for each way to stop, with two servers in network namespaces, the tasks of the role, keepalived 2.2.8 and nginx 1.24.0.
The lab replaces `systemctl`, the container program and the role `sys-svc-webserver-core` with small stand-ins, and it uses nginx in place of the openresty container.
The visitor asks the shared address without a pause.
The time runs from the stop to the first answer of the other server.

| Round | Holder loses power | Cable is pulled | Proxy hangs | Clean stop |
|---|---|---|---|---|
| 1 | 3.27 s | 3.26 s | 5.18 s | 0.36 s |
| 2 | 3.26 s | 3.25 s | 5.18 s | 0.36 s |
| 3 | 2.95 s | 3.25 s | 4.53 s | 0.36 s |
| 4 | 3.25 s | 2.95 s | 5.19 s | 0.36 s |
| 5 | 2.94 s | 3.25 s | 4.85 s | 0.36 s |
| 6 | 3.25 s | 3.25 s | 5.17 s | 0.36 s |
| 7 | 2.93 s | 2.93 s | 4.53 s | 0.36 s |
| 8 | 3.27 s | 3.25 s | 5.18 s | 0.36 s |
| 9 | 3.25 s | 2.93 s | 4.86 s | 0.36 s |
| 10 | 2.93 s | 3.26 s | 5.18 s | 0.36 s |

After each round the first server came back, and 8 s later the address was still on the other server alone, in all 40 rounds.
A real switch can remember the old place of the address a little longer than the bridge in this test.

## Acceptance Criteria

The tests in `test_shared_address.py` need root, `keepalived`, `nginx`, the headers-more module, `iproute2`, `procps` and `curl`, and skip without them.
The runner of the workflow `call-test.yml` has no `keepalived`, so there they skip, and a green run says nothing about them.
A ticked criterion that names one of them passed on a machine with these tools.

### Role

- [x] A host without the group `svc-net-keepalived` gets no package and no task of the role except one look for its leftovers. `make test-integration INFINITO_TEST_PATTERN=test_package.py`, and `TestRemoval` in [test_shared_address.py](../../roles/svc-net-keepalived/tests/integration/python/test_shared_address.py) runs the step twice on such a host, and the second run changes nothing.
- [x] Each of these fails the deploy with a message, before the role changes anything: unset or blank settings, half an address, a router id out of range, a host missing from `members` or named twice, a member without name, interface or address, an own address or interface the server does not have, an address used twice, a `networks.internet.ip4` other than the shared address, an unusable trusted proxy, and a second host in the group. A host with usable settings passes. `make test-integration INFINITO_TEST_PATTERN=test_refusals.py`
- [x] In swarm mode the role stops the deploy before it changes anything, with a message that names the swarm as the reason, and no other fault gets that message. `make test-integration INFINITO_TEST_PATTERN=test_refusals.py`
- [x] One, two and three servers render one shared address, their own interface, falling priorities in list order, and every other server as peer. `make test-unit-python INFINITO_TEST_PATTERN=test_rendering.py`
- [x] In a second deploy the tasks of the role report `changed=0` on every server, and the holder keeps the address. `test_a_second_deploy_changes_nothing`
- [x] A deploy of a server stops while another one holds the address, also a deploy of a single app, and the address stays there. `test_a_server_does_not_deploy_while_another_one_holds_the_address`
- [x] New settings that keepalived could not load are loaded by the next deploy. `test_the_next_deploy_loads_what_the_last_one_could_not`
- [x] A proxy taken off `trusted_proxies` loses its trust with the next deploy that ends well, also when the reload failed before. Until then the server keeps the address and the old rules, also when something else reloads the proxy. `test_a_removed_proxy_loses_its_trust_after_a_failed_reload_too`
- [x] A deploy that was cut off between writing the rules of the proxy and loading them is finished by the next one. `test_the_next_deploy_finishes_one_that_was_cut_off_before_the_reload`
- [ ] A deploy ends with an error when another server took the address while it ran. `test_a_deploy_ends_with_an_error_when_the_address_has_moved`
- [x] After a host left the group, the removal step of a full deploy leaves neither the address nor a file of the role on it, also after a first deploy that failed half way, and the running proxy no longer answers the health check, also when its reload failed at first. `TestRemoval`
- [ ] A certificate renewal on the holder leaves the address where it is.

### Switch

- [x] When the holder loses power, the other server answers within 6 s, and the address stays there after the return. `test_the_other_server_answers_when_the_holder_loses_power`
- [x] The same holds within 6 s for a pulled cable and within 2 s for a stopped keepalived. `test_the_other_server_answers_when_the_cable_is_pulled`, `test_the_other_server_answers_when_keepalived_is_stopped`
- [x] When the proxy of the holder accepts connections but never answers, the other server answers within 10 s. `test_a_holder_whose_proxy_hangs_gets_no_traffic`
- [x] Of three servers the last healthy one answers when one has lost power and the proxy of another hangs. `test_the_last_healthy_server_answers_when_two_are_gone`
- [x] A server that starts with a broken proxy leaves the address alone, even when no other server holds it, and takes it once the proxy answers. `test_a_server_that_starts_with_a_broken_proxy_leaves_a_free_address`
- [x] A program can bind the shared address on a server that waits for it. `test_a_service_can_bind_the_address_on_a_waiting_server`
- [x] VRRP messages with the highest priority, one a second from an address outside `members` or with the TTL of a routed packet, do not move the address, also when the holder is not the first in `members`. `test_a_foreign_vrrp_message_does_not_take_the_address`

### Visitor's address

- [x] 27 forged address headers from outside, among them `X-Forwarded-For`, `X-Real-IP`, `Forwarded` and `Client-IP`, do not reach the app, which receives the real address of the visitor. `test_a_forged_address_header_from_outside_does_not_reach_the_app`
- [x] A proxy in `trusted_proxies` can name the visitor, and a visitor cannot forge an address through it. `test_a_trusted_proxy_names_the_visitor`, `test_a_visitor_cannot_forge_through_a_trusted_proxy`

### Documentation

- [x] [shared-address.md](../administration/shared-address.md) shows a drawing of the setup, how to test the switch and how to go back.

### Proof on a deployed host

- [ ] A Compose deploy with the role ends without a failed task, holds the address on the interface and answers `204` on it through the real openresty container. The role's `tests/e2e/cli/test.sh` checks it.
- [ ] On that host the address leaves within 15 s after `openresty` is stopped and returns within 60 s after it is started again. The same script checks it.
- [ ] A container that publishes a port on `networks.internet.ip4` starts on a server that does not hold the address.
