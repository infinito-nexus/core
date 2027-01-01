# One address in front of several servers 🔀

Use this page when you run your own servers and want them to answer on one shared address.
When the server that holds the address stops, another one takes it.
It is not for a swarm or for most rented cloud servers, and it does not copy your data.
The role behind it is [svc-net-keepalived](../../roles/svc-net-keepalived/README.md).

## The setup 🗺️

```mermaid
flowchart TD
    visitor["Visitor"] -->|"name in DNS"| address(["Shared address<br/>192.0.2.100"])
    address ==>|"now"| one["server-1<br/>192.0.2.11<br/>openresty, apps<br/>keepalived"]
    address -.->|"when server-1<br/>stops"| two["server-2<br/>192.0.2.12<br/>openresty, apps<br/>keepalived"]
    one -->|"VRRP: I am alive,<br/>every second"| two
```

openresty is the web proxy in front of the apps.
keepalived is the program that moves the address, and it asks openresty every 2 seconds whether it is healthy.
The holder tells the others every second that it is alive. This message is called VRRP, the Virtual Router Redundancy Protocol.

A server takes the address when it hears nothing from the holder and its own proxy is healthy.
A repaired server does not take the address back, so a repair causes no second break.

## What it does not do ⚠️

- **It moves the address, not the data.** Each server has its own databases and files. The second server shows its own data, so copy or share the data yourself before you rely on the switch.
- **It does not work in a swarm.** There only one server has the configuration of the proxy, so no other server could answer. The deploy refuses it.
- **It does not work in many rented networks.** They ignore a server that announces an address the provider did not assign to it. Rent a load balancer there, or put HAProxy on two small servers in front.
- **It covers IPv4 only.** Keep `NETWORK_IP_FAMILIES: [ipv4]` and `ip6: ""` in the settings below, because the `standard` flavor needs an IPv6 address on every server, see [IPv6](configuration/ipv6.md), and delete the AAAA records of the names behind the shared address.
- **It does not make a mail server double.** Two mail servers have two sets of mailboxes and signing keys. Mail also leaves with the server's own address, so the SPF record must name that address too. A deploy with `DNS_PROVIDER: cloudflare` writes this record anew, so add the address again afterwards.
- **It does not add power.** One server answers at a time. An overloaded proxy fails the health check like a broken one, so the address moves away from it.

## What you need 📋

- Two or more own servers in the same network segment, connected by a switch.
- One free IPv4 address of that segment that no device uses and no DHCP server hands out.
- IP protocol 112 (VRRP) allowed between the servers in every packet filter.
- A segment you trust, because VRRP does not prove who sent a message.
- TLS certificates from the DNS challenge, so `CERTBOT_ACME_CHALLENGE_METHOD` is not `webroot`. The HTTP challenge fails on a server that does not hold the address.
- One inventory for each server, see the [Deploy Guide](deploy.md). Its host has the name that `members` lists, so not `localhost`.

To rename the host of an inventory, move `host_vars/localhost.yml` to `host_vars/server-1.yml` and replace every `localhost:` in `devices.yml` with `server-1:`.
When you deploy on the server itself, `host_vars/server-1.yml` needs the line `ansible_connection: local`.

The role owns `/etc/keepalived/keepalived.conf` and replaces a file you wrote there yourself.
It also gives openresty two rules. openresty drops the known address headers a visitor sends, and it closes a connection that has not sent its request headers after 10 seconds.

## Set it up 🛠️

Save this block as `/etc/infinito.nexus/shared-address.yml`, with the same content for every server.
The command `ip -brief address` on a server shows its interface and its own address.

```yaml
NETWORK_IP_FAMILIES: [ipv4]

networks:
  internet:
    ip4: 192.0.2.100
    ip6: ""

applications:
  svc-net-keepalived:
    networks:
      shared:
        address: 192.0.2.100
        router_id: 51
        members:
          - host: server-1
            interface: eth0
            address: 192.0.2.11
          - host: server-2
            interface: eth0
            address: 192.0.2.12
        trusted_proxies: []
```

| Setting | Meaning |
|---|---|
| `NETWORK_IP_FAMILIES` | The IP families of the server. A new inventory starts with IPv6 next to IPv4, which the shared address does not cover. On a server that already runs with both, deploy every app once with `--migrate`. |
| `networks.internet.ip4` | The address DNS records and public ports use. It is the shared address on every server. |
| `address` | The shared address. |
| `router_id` | A number from 1 to 255 that no other VRRP group in the segment uses. |
| `members` | Every server that shares the address, with its inventory name, network interface and own address. The first one wins when nobody holds the address yet. |
| `trusted_proxies` | Addresses or networks of proxies in front of the shared address, for example a content delivery network. Name only proxies that write the visitor into `X-Forwarded-For` themselves. Keep `[]` when visitors connect directly. With a proxy here, the access log holds the visitor's address instead of the proxy's, so cover it in your privacy notice and log retention. |

Merge the block into the inventory of each server.
The command also adds the host to the group `svc-net-keepalived`.
For another server, replace `server-1` in both paths and after `--host`:

```bash
infinito administration inventory provision /etc/infinito.nexus/inventories/server-1 \
  --inventory-file /etc/infinito.nexus/inventories/server-1/devices.yml \
  --host server-1 \
  --include svc-net-keepalived \
  --vars-file /etc/infinito.nexus/shared-address.yml
```

You MUST NOT paste the block into a file in `host_vars` by hand.
That file already has a key `applications`, and a second one hides the first with all its passwords.

### Deploy 🚀

A deploy calls the apps by their public names, so the server you deploy MUST hold the address. The deploy stops with a message when another server holds it, also when you deploy a single app with `--id`.
On the first deploy of a server nobody reaches the apps from step 2 until its proxy runs. For the very first server this starts with step 1.
Take a maintenance window for each deploy of a member, and run the commands on the servers as root:

1. Only before the very first deploy: point every app name at the shared address, delete the records with the old addresses, and wait until the old records have expired. Keep the names you log in with on each server's own address. With `DNS_PROVIDER: cloudflare` a deploy adds new records but leaves most old ones.
2. Run `systemctl stop keepalived` on every other server that already has it. Otherwise the address can move there while the deploy restarts the proxy. The deploy then changes the apps of the other server and ends with an error.
3. Deploy the server from its own inventory. For another server, replace `server-1` in both paths:

   ```bash
   infinito administration deploy dedicated /etc/infinito.nexus/inventories/server-1/devices.yml \
     --password-file /etc/infinito.nexus/inventories/server-1/.password
   ```

   It worked when the output ends with `Script ended at` and `ip -brief address show to 192.0.2.100` prints a line on this server.
4. Run `systemctl start keepalived` on the servers of step 2. The address stays on the server you deployed.
5. Repeat steps 2 to 4 for the next server.

The first deploy MUST run without `--debug` and `--validate true`, because both ask a public name before the address exists.
A dry run with `--check` fails before the first deploy, because it creates no folders.

## Test the switch 🧪

Run the test when a short break does not hurt.

1. Find the holder. Run this on every server, only one prints a line:

   ```bash
   ip -brief address show to 192.0.2.100
   ```

   When two servers print a line, a packet filter between them blocks IP protocol 112, or the blocks in their inventories differ.
   When none does, no server has a healthy proxy, or keepalived is stopped.

2. Ask the shared address twice a second from a computer that is not a member:

   ```bash
   watch --interval 0.5 "curl --silent --max-time 1 --output /dev/null \
     --write-out '%{http_code}' --header 'Host: keepalived.invalid' \
     http://192.0.2.100/"
   ```

   It shows `204` while a healthy server answers and `000` during the switch. A clean stop can be too short to show.

3. Stop the holder in one of the ways below. Step 1 now finds the address on another server.
4. Start it again. The address stays where it is.

| What stops | How to test it | Time until another server answers |
|---|---|---|
| The server loses power or its cable | Pull the plug or the cable | About 3 seconds |
| The proxy hangs | `docker pause openresty`, later `docker unpause openresty` | 4 to 6 seconds |
| You stop it for maintenance | `systemctl stop keepalived`, later `systemctl start keepalived` | Under 1 second |

When a broken network hides two working servers from each other, both hold the address.
Once they see each other again, the one that stands first in `members` keeps it.

## Go back 🔙

Decide which server stays, and take the setup away in this order:

1. On every server that does not stay, run `systemctl disable --now keepalived`. The server that stays now holds the address.
2. In the inventory of the server that stays, set `networks.internet.ip4` to its own address, and `ip6` too when it had one before. Remove the host from the group `svc-net-keepalived` and delete the key `svc-net-keepalived` below `applications`.
3. Point every app name at that address, add the AAAA records again when you set `ip6`, delete the records with the shared address, and wait until the old records have expired. A mail server answers on the new address only after step 4, so keep the time between the two short.
4. Deploy the server that stays, without `--id` and without `--skip-cleanup`. The deploy stops keepalived, removes the shared address, deletes the files of the role and takes its header rules out of the proxy.
5. Deploy another server again only after you gave it names of its own and made the change of step 2 there too. With the old names its deploy would reach the server that stays.
6. Run `ip -brief address show to 192.0.2.100` on every server. It prints nothing.

The package keepalived stays installed and switched off.
The kernel setting `net.ipv4.ip_nonlocal_bind` stays active until the next reboot.

### Without a deploy ⏱️

When you have no time for a deploy, stop the switching by hand and pin the address to one server.

1. On **every** server:

   ```bash
   systemctl disable --now keepalived
   ```

2. Only on the server that stays, with its own interface in place of `eth0`:

   ```bash
   ip address add 192.0.2.100/32 dev eth0
   arping -U -c 3 -I eth0 192.0.2.100
   ```

   The second command tells the network where the address is now. On Debian and Ubuntu it comes with the package `iputils-arping`.

The address stays until the next reboot.
Before you deploy any member again, run `systemctl enable --now keepalived` on the server with the pinned address, then on the others.
Otherwise two servers hold the address.
