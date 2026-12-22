# Incus

## Description

[Incus](https://linuxcontainers.org/incus/) is a manager for system containers and virtual machines. It runs QEMU/KVM virtual machines with their own kernel, stores their disks in copy-on-write storage pools and exposes everything through a REST API that clients reach with TLS client certificates.

## Overview

This role turns a Debian or Arch host into the local hypervisor for agent VM workspaces and for persistent instances. It installs Incus, creates the storage pool on a copy-on-write driver, and with `services.incus.agents.enabled` on (the default) an agent bridge without NAT and one restricted project `agents-<instance>` per Infinito.Nexus instance. The agent broker (`svc-ai-agent-broker`) clones one VM per task from the agent VM template into that project and destroys it when the task ends. `services.incus.instances` adds named, long-lived instances, each in its own restricted project.

## Features

- **Hardware virtualization where a VM runs:** The deploy refuses a host without `/dev/kvm` when agents are enabled, workspaces are enabled or an instance is a `virtual-machine`, and says how to enable VT-x, AMD-V or nested virtualization. A host with containers only deploys without `/dev/kvm`. The development runner still declares `/dev/kvm` in `requires_devices`, because the role's default enables agents.
- **Copy-on-write clones:** The agent storage pool uses btrfs, zfs or an lvm thin pool; the `dir` driver is refused because it copies the whole disk per clone.
- **Capacity check:** The deploy refuses a host whose free memory or storage is below the warm pool plus `agents.max_running` times the largest agent VM size plus the reserve in `services.incus.agents.reserve`.
- **Restricted project:** `agents-<instance>` allows unprivileged instances only, pool-managed disks only (no host path), managed network cards on the agent bridge only and no low-level VM options.
- **Agent bridge:** `services.incus.network` is a bridge without NAT and without IPv6, so a VM leaves the host only through the egress proxy the agent firewall compiles.
- **Broker channel:** Secrets and tool calls reach a VM over vsock, through the Incus agent inside the VM, and only after the broker assigned the VM to a task; never through cloud-init, the instance configuration or a file in the template.
- **Secure boot:** The zfs kernel module of the template is built by DKMS and is not signed, so the agent project's default profile sets `security.secureboot` to `services.incus.agents.secure_boot`, `false` by default.

## Agents Switch

`services.incus.agents.enabled` (default `true`) carries everything the agent broker needs. With it off, the deploy creates no project `agents-<instance>`, no bridge `agentbr0` and no warm pool, and runs no capacity check of the broker, so `svc-ai-agent-broker` is not required. A host that only runs persistent instances, such as a single Raspberry Pi, turns it off.

## Persistent Instances

`services.incus.instances` (default `{}`) declares named, long-lived instances, keyed by a name matching `^[a-z][a-z0-9-]{0,30}$` that also names the instance's inventory host:

```yaml
instances:
  pi-agent:
    type: container          # virtual-machine | container
    image: images:debian/13
    limits:
      cpu: 2
      memory: 4GiB
      disk: 32GiB
    ipv4: 192.168.244.10     # static address on services.incus.instance_network
    devices:
      gpu: false             # container only: /dev/dri as a physical gpu device
      unix_char: []          # container only: host character device paths
      usb: []                # "vvvv:pppp" vendor:product pairs, lowercase hex
      gid: null              # container only: group id inside the instance that owns the gpu, unix_char and usb nodes; null keeps root
      proxy: []              # container only: [{listen: "tcp:0.0.0.0:8080", connect: "tcp:127.0.0.1:80"}]
      wifi: null             # container only: host WiFi interface (e.g. wlan0) moved into the instance
      hotplug: []            # container only: "vvvv:pppp" USB ids whose character nodes follow the device in and out
    shared_directory: null   # or {source: /abs/host/path, path: /abs/in/instance, readonly: false}
    autostart: true
    nesting: false           # container only: security.nesting for Docker inside
    secure_boot: true        # virtual-machine only: security.secureboot; false for images without signed boot
    lan_egress: []           # [{cidr: 192.168.1.10/32, proto: tcp, port: 1883}]: private networks the instance may reach
    snapshot_certificate: false
    snapshot_keep: 10        # with snapshot_certificate: how many of the newest snapshots the host helper keeps
    snapshot_protect: 3      # with snapshot_certificate: how many of the oldest snapshots the host helper never deletes
```

- **One restricted project per instance:** `home-<name>` is `restricted`, admits unprivileged containers only, blocks low-level options of containers and VMs, allows nesting only when `nesting` is true, allows `gpu`, `unix-char`, `usb` and `proxy` devices each only when the instance lists one, allows exactly the one `shared_directory.source` as a host path (pool-managed disks otherwise), admits managed NICs on the instance network only, allows snapshots and holds one instance. Any other `restricted*` or `limits.*` key set out of band is unset on the next deploy. A changed `shared_directory.source` or network is admitted next to the old one until the instance carries the new device, and only then narrowed to it, so Incus never sees a running device its project refuses.
- **The project allows a device kind, the instance config pins the device:** `restricted.devices.usb: allow` admits every USB device, not only the declared pair. What keeps the instance on its declared devices is that only root on the host edits the instance config: no certificate the role issues ever holds `can_edit`.
- **Exactly the declared config, devices and profiles:** The instance gets its root disk in the storage pool with `limits.disk` as size, a NIC on the instance network with `security.mac_filtering`, `security.ipv4_filtering`, `security.port_isolation` and the static `ipv4.address`, and the GPU, character devices, USB devices and shared directory it lists. The reconcile writes exactly the declared config keys plus the `volatile.*` and `image.*` keys Incus keeps for itself, exactly the declared devices and no profile, so a key set out of band (`security.privileged`, `raw.*`) or a device inherited from a profile is gone after the next deploy. `limits.cpu`, `limits.memory`, `boot.autostart` and, for a VM, `security.secureboot` follow the declaration.
- **Host ports:** Each `devices.proxy` entry becomes an Incus `proxy` device `proxy<index>`: Incus listens on the host at `listen` and forwards every connection to `connect` inside the container, so the LAN reaches a service of the instance although `instbr0` takes no LAN ingress. Both ends read `<tcp|udp>:<ipv4>:<port>` with the same protocol and a port from 1 to 65535; `connect` is usually `127.0.0.1` of the container. The project `home-<name>` sets `restricted.devices.proxy` to `allow` only while the instance lists a proxy. The renderer and validator live in `filter_plugins/incus_proxy.py`.
- **WiFi:** `devices.wifi` names a host WiFi interface that the container takes over whole, for example to join a robot's own access point. Incus adds it as a physical NIC `wifi` under the same name, and liblxc moves its wireless phy into the container with `iw`, so the host loses the interface while the container runs. The container configures it itself (`wpa_supplicant`, DHCP); the host's uplink must run over another interface. While the instance lists one, the project `home-<name>` sets `restricted.devices.nic` to `allow` instead of `managed` and adds the interface to `restricted.networks.access`, because Incus counts a host interface as an unmanaged network and otherwise refuses it with "Network not allowed in project". The role installs `iw` and `rfkill` and lifts a soft rfkill block on the host, because the container cannot lift it and Raspberry Pi OS blocks WiFi until a country is set. The renderer and validator live in `filter_plugins/wifi.py`.
- **Pluggable devices:** A `unix_char` path is optional (`required: false`): the instance starts while it is missing and Incus adds the node once it appears, so an unplugged camera no longer keeps the instance stopped after a reboot. For a USB device whose node numbers move (a sound card that comes up as `controlC2` or `controlC3`, a camera as `video0` or `video2`), `devices.hotplug` names its `vendor:product` id instead: Incus adds a `unix-hotplug` device `hotplug<index>` that passes every character node of that USB device under its host path and follows it in and out. The project `home-<name>` sets `restricted.devices.unix-hotplug` to `allow` only while the instance lists one. The renderer and validator live in `filter_plugins/hotplug.py`.
- **Refusals:** The deploy refuses a list of shared directories, a relative or missing source, `gpu`, `unix_char`, `gid`, `proxy` or `nesting` on a `virtual-machine`, a `gid` that is no integer from 0 to 65535, a malformed USB pair, a malformed proxy end, a proxy whose ends differ in protocol, a host protocol and port two proxies of the host listen on, a `wifi` that is no interface name, sits on a `virtual-machine` or names an interface another instance takes, a `hotplug` that lists no lowercase USB ids or sits on a `virtual-machine`, an unknown `type` and a malformed name, before it changes anything.
- **Lifecycle:** A missing instance is created and started. An existing one has its config and devices reconciled in place; Incus applies most container changes live, but a VM rejects some live changes (memory, CPU or device hot-plug on some guests), and the deploy then fails loudly with the Incus error instead of restarting the instance behind the operator's back: stop it, deploy, start it. The deploy never deletes an instance that left the inventory, it reports it. Project grants are widened before the instance changes and narrowed after it, so removing a device does not collide with the project's restrictions. The role enables `incus.service` next to `incus.socket`: with the socket alone the daemon first starts on the first client call, so after a host boot an instance with `boot.autostart` stays stopped until someone talks to Incus.
- **Rendering:** `filter_plugins/incus_instances.py` renders the project (`incus_instance_project`), the config (`incus_instance_config`), the devices (`incus_instance_devices`) and the reconciled body (`incus_instance_wanted`), and `tasks/instances.yml` applies them.

## Instance Network

`services.incus.instance_network` (default `instbr0`, `192.168.244.1/24`, `nat: true`) is the managed bridge of the persistent instances, separate from the agent bridge. The deploy creates it as soon as one instance is declared. Every instance NIC carries `security.port_isolation`, so two instances on the bridge cannot reach each other at layer 2.

- **Host ports:** The role's firewall fragment (`templates/nftables.conf.j2`, loaded through `svc-net-firewall`) drops every packet from the bridge to the host except replies, DNS and DHCP of the bridge, and the API listener for its admitted sources.
- **Forwarding:** The same fragment drops forwarded traffic between the bridge and any interface but the uplink (`INCUS_INSTANCE_UPLINK`, the interface of the default route), so an instance reaches neither a Docker network, a published container port, the agent bridge nor a workspace bridge.
- **LAN:** Through the uplink the fragment drops every private range by default: `10/8`, `172.16/12`, `192.168/16`, `100.64/10` (carrier NAT), `169.254/16` (link local, cloud metadata), `fc00::/7` and `fe80::/10` (`INCUS_INSTANCE_PRIVATE_RANGES`). An instance reaches a LAN service only through its own `lan_egress` entries, each one CIDR, protocol and port, accepted only from that instance's address.
- **Egress next to Docker:** Docker sets the FORWARD policy to DROP, which also cuts the NAT egress of the bridge. A fragment cannot overrule that drop, so the host helper keeps two `DOCKER-USER` rules: out from the bridge to the uplink, and replies back. It runs on every start of `docker.service` and every minute; on a host without Docker it changes nothing.
- **Host helper lifetime:** The root-owned timer `svc-virt-incus` (`files/python/script.py`) runs while at least one instance is declared, and once none is the deploy removes its `DOCKER-USER` rules, stops it and deletes its units and script.

## Snapshot Certificate

`snapshot_certificate` is off on every instance by default; it reads `true` and `"true"` alike, the way the validator does. While no instance opts in, the deploy never touches an `authorization.client.tls-restricted` or `authorization.scriptlet` it did not write, so every restricted certificate, the workspace certificates included, keeps the behaviour the operator configured.

For an instance with `snapshot_certificate: true` the deploy generates a secp384r1 key pair on the controller, trusts the certificate as `snap-<name>` restricted to `home-<name>` with the description `infinito:svc-virt-incus:snapshot`, and pushes certificate and key into the instance at `/etc/infinito/incus-snapshot/client.crt` and `client.key`, mode `0600`, owner root. It routes restricted certificates through the scriptlet `templates/authorization.star.j2`, whose first line `OWNER = "infinito:svc-virt-incus:snapshot"` marks it as the role's. The scriptlet allows a granted fingerprint `can_view` on its project and its own instance, and `can_manage_snapshots` on its own instance only for `POST /1.0/instances/<name>/snapshots`, the call that creates a snapshot. It denies every other request of a restricted certificate, so the instance can never delete, rename or edit a snapshot, its own restore points included. This needs the request fields `details.Method` and `details.Path` in the scriptlet; an Incus without them fails the scriptlet, which refuses the request, and the CLI test reports it. The instance reaches the API through `services.incus.api`, and the deploy admits its `ipv4` as an API source.

- **Never `can_edit`:** Incus gates `PUT /1.0/instances/<name>`, the call that restores a snapshot, behind `can_edit`, the same entitlement that rewrites the instance's config and devices. The snapshot certificate never gets it, so an instance cannot widen its own devices.
- **Restore through the host helper:** An instance asks for a restore by creating a snapshot named `restore-to-<snapshot>`. While an instance opts in, the host helper serves only instances whose trust entry carries the role's description and is restricted to exactly their project: it deletes the request and runs `incus snapshot restore --diskonly` of that instance to `<snapshot>`, and ignores a request whose target is no snapshot of the same instance or is a request itself. Without an opt-in the helper reads no instance.
- **Bounded snapshots:** The certificate can create snapshots but never delete one, so the host helper rotates them: after serving requests it keeps the oldest `snapshot_protect` snapshots (default 3, a whole number of at least 0) and the newest `snapshot_keep` snapshots (default 10, a whole number of at least 1) of each opted-in instance and deletes the ones in between, snapshots the operator took by hand included. A compromised instance that floods snapshots therefore pushes out only the middle window, never the protected baselines; the operator deletes an outdated baseline by hand. A served instance the helper has no count for keeps all its snapshots, logs an `ALERT` line and fails the unit.
- **A restore never brings back revoked access:** A snapshot carries the config, devices, profiles, description and `boot.autostart` it was taken with, and the project admits a whole device kind, so a full restore would hand back a device or shared directory the operator has since revoked; up to Incus 7.3 a restore does not run the project's device checks at all. The helper therefore restores the disk only (API extension `instance_snapshot_disk_only_restore`, Incus 6.22 and LTS 6.0.6 onward): the instance keeps its declared config, devices, profiles, description and autostart, and Incus stops and restarts it only if it was running. From Incus 7.7 every restore, disk-only included, checks the snapshot against the project, so a restore to a snapshot whose config still holds a since-withdrawn device kind is refused. A server without the extension would ignore the field and restore everything, so the deploy refuses `snapshot_certificate` there, naming the extension and the versions, and the helper serves no request, logs an `ALERT` line and fails its unit.
- **Deploy and helper never overlap:** The deploy holds the pause file `/run/svc-virt-incus.pause`, which every new helper pass honours by serving no request, stops the timer, waits until a running pass has finished, and stops the service, which drops a start queued behind `docker.service`. Only then does it apply routing, instances and trust. Its `always` releases the pause file and starts the timer again, unless no instance is declared and the helper is retired next.
- **Limitations:** Debian 13 ships Incus 6.0.4, which lacks disk-only restore, so `snapshot_certificate` needs Incus from another source there. On a zfs pool, restoring to a snapshot that has newer snapshots fails unless the operator sets `zfs.remove_snapshots` on the pool, which deletes those newer snapshots; the role never sets it. From Incus 7.7 a restore to a snapshot whose config holds a since-withdrawn device kind is refused.
- **Routing before trust:** The deploy runs the snapshot step twice. Before any instance is touched it refuses a foreign authorization and routes restricted certificates through the scriptlet with the grants of the certificates already trusted; only then does it trust and push a new certificate, which the scriptlet denies everything until the second pass grants it. A deploy that stops in between leaves a certificate without rights, never one with the project's full rights.
- **Ownership:** Only trust entries with the role's description are revoked or re-issued, and the scriptlet keys are reset only while their scriptlet starts with the role's `OWNER` line. Opting in on a host whose scriptlet or `authorization.client.tls-restricted` someone else set (for example `openfga`) is refused, so the operator merges it by hand.
- **Exclusions:** The deploy refuses `snapshot_certificate` next to `services.incus.workspaces.enabled`, because the scriptlet would also judge the workspace certificates, and without `services.incus.api.enabled`.
- **Incus version:** The Incus documentation names no minimum version for `authorization.client.tls-restricted`, the scriptlet, or `log_info` inside it; the CLI test is the proof on the deployed version, and it fails when the scriptlet is never asked a pair the template grants.

The CLI test logs every `(object, entitlement)` pair Incus asks the scriptlet during create and list of a snapshot and fails when a pair the template grants is never asked. It also proves that the certificate gets `403` for a config `PATCH`, a config `PUT`, a restore `PUT`, file push and pull, the console, exec, a state change, a backup, an instance and a volume create in its project, delete, and its own snapshot's delete, rename and edit, and that a `restore-to-` request restores the instance within three minutes. Calls on another instance may answer `404` instead: Incus hides an object the caller may not view rather than admit it exists.

## Raspberry Pi

- The Raspberry Pi 5 GPU (`/dev/dri`) cannot be passed into a virtual machine; an agent that needs it runs in a `container` instance with `devices.gpu: true`.
- A Pi 5 with a 64-bit kernel offers `/dev/kvm`, so `virtual-machine` instances run there too.
- Its root filesystem is usually ext4, so the storage pool must be a loop-backed btrfs pool, zfs or an lvm thin pool; the `dir` driver is refused.
- A Pi that only hosts persistent instances sets `services.incus.agents.enabled: false`.

## Package Source

`services.incus.source` picks where Incus comes from. `distribution` (the default) installs the distribution's own packages. `zabbly` installs the [Zabbly](https://github.com/zabbly/incus) LTS 6.0 build on Debian and refuses every other distribution. The deploy downloads `https://pkgs.zabbly.com/key.asc`, installs it as `/etc/apt/keyrings/zabbly.asc` only when the file is exactly one armored block whose checksum matches and whose only primary key is `4EFC590696CB15B87C73A3AD82CC8797C838DCFD`, and adds the deb822 source `https://pkgs.zabbly.com/incus/lts-6.0` for the host's codename and architecture, signed by that keyring. Zabbly versions carry the epoch `1:`, so apt prefers them over Debian's build without a pin, and the next deploy's system upgrade moves a host that already runs Debian's Incus to the Zabbly build. The same holds on a host where `svc-virt-showroom` installs Incus before this role adds the repository. Debian's `ovmf` and `qemu-system-x86` stay installed next to the QEMU the Zabbly package bundles. On Debian and Ubuntu the deploy also installs `dnsmasq-base`: every Incus-managed bridge runs the `dnsmasq` binary, which the Zabbly and the Debian Incus packages only recommend, and the full `dnsmasq` package would start a system DNS service on port 53.

## API Listener

`services.incus.api.enabled` (default `false`) sets `core.https_address` to `services.incus.api.listen` (default `[::]:8443`); with it off, the deploy unsets the key and the API stays on the local socket. The role's nftables table `infinito_svc_virt_incus` drops every connection to that port whose source is not in `services.incus.api.allowed_sources`: the egress addresses of the provision runner and, in a test deployment, of the e2e stack. An empty list admits no one. The deploy stores the fields `endpoint` (`INCUS_API_ENDPOINT`, `https://<host>:<port>`), `certificate` (the server certificate) and `fingerprint` (its SHA-256) in OpenBao at `platform/data/provision/incus-<host>`; the provision runner takes `endpoint` as `INCUS_ADDR` and pins `certificate` instead of trusting the server blindly. The endpoint is read inside containers, the provision runner and the Playwright container, where a loopback name points at the container itself, so a `<host>` in `NETWORK_LOOPBACK_HOSTS` (the dev stack's `localhost`) is recorded as `host.docker.internal`, which both containers pin to the host; any other `<host>` is recorded as it stands and must resolve from a container. The pinned certificate also sets the name the client checks: it trusts that one certificate and checks its first DNS name, so the name in the endpoint does not have to match it. `core.remote_token_expiry` is `services.incus.remote_token_expiry` (`1H`, an Incus expiry expression: `M` minutes, `H` hours, `d`, `w`, `m`, `y`), so a join token issued by hand for another client dies unused.

## Workspace Projects

With `services.incus.workspaces.enabled` on, `workspace apply` creates the project `ws-<id>` and `workspace destroy` removes it:

- **Virtual machines only:** `ws-<id>` carries the restrictions of the agents project and adds `limits.containers` 0, because a container shares the host kernel with the other services of the host.
- **Plan limits:** `services.incus.workspaces.limits` sets `limits.instances`, `limits.cpu`, `limits.memory` and `limits.disk`. The default profile gives each instance `services.incus.workspaces.instance` as its size, a root disk in the agent storage pool and a NIC with `security.mac_filtering`, `security.ipv4_filtering` and `security.ipv6_filtering`, so an instance sends from its own addresses only.
- **Restricted certificate:** The platform runner generates the workspace's client key pair inside its task and writes the certificate and the private key to `tenant/data/ws-<id>-provision/incus`. The Incus host receives the certificate only, through `incus config trust add-certificate --restricted --projects ws-<id>` on the local socket, so the trust entry reaches `ws-<id>` alone and no join token for a workspace exists.
- **Destroy:** `workspace destroy` refuses while `ws-<id>` holds an instance, and otherwise removes the trust entry, the images, profiles and volumes the project still holds, the project, its bridge and the OpenBao key.

## Routed Subnet

The provider routes a public IPv4 and IPv6 subnet to the host, named by `services.incus.workspaces.subnet.ipv4` and `.ipv6`; with workspaces on and either one unset, the deploy refuses to run. Each workspace gets its own bridge `wsbr<11 hex of the id>` with a `/28` IPv4 and a `/64` IPv6 slice of them (`services.incus.workspaces.slice`), the gateway on the first address, `ipv4.nat` and `ipv6.nat` false and stateful DHCPv6. The host routes the addresses and holds no NAT rule and no network forward for an instance. The role's nftables table forwards nothing between two workspace bridges, nor between a workspace bridge and the agent bridge.

## Further Resources

- [Incus documentation](https://linuxcontainers.org/incus/docs/main/)
- [Incus project restrictions](https://linuxcontainers.org/incus/docs/main/reference/projects/)
