# NFS Server

## Description

[NFS](https://en.wikipedia.org/wiki/Network_File_System) (Network File
System) is a kernel-level protocol for sharing files over a network.
The server exports a directory tree under defined access rules; clients
mount it as if it were a local filesystem.

## Overview

This role installs an NFS server in one of two flavors, the distro kernel server or userspace nfs-ganesha, selected per deployment.
Both export the swarm state path; ganesha also exports the export base and squashes root there.
Every export admits the storage nodes and the addresses the inventory adds, and nobody else, see [Who may mount](#who-may-mount).
Export options come from `vars/main.yml` for the kernel flavor and from the ganesha configuration template for ganesha.
NFS server HA, Kerberos integration, and client-side mounting are out of scope; client mounts are handled by `svc-storage-nfs-client`.

## Features

- **Distro-aware install:** Installs `nfs-kernel-server` on Debian / Ubuntu, `nfs-utils` on Arch / RHEL / Fedora / Alpine.
- **Inventory-driven ACL:** The admitted addresses derive from the `svc-swarm-node` and `svc-storage-nfs-client` groups plus one list in the inventory; any other host cannot mount.
- **One flavor at a time:** The role stops and disables the server of the flavor the inventory does not select.
- **Reload-on-change:** Re-running the role overwrites the server configuration with the current addresses; the handler reloads the kernel server with `exportfs -ra` or restarts ganesha only when the file changed.

## Administration

### Who may mount

- **Storage nodes:** Every host in the `svc-swarm-node` or the `svc-storage-nfs-client` group, or the server itself when both are empty.
  Each run of this role asks every node which address it reaches `storage.nfs.server` from and admits exactly that address, on a WireGuard mesh the node's mesh address.
  A node that joins later is admitted once this role ran again on the server.
- **Additional addresses:** Every entry of `SVC_STORAGE_NFS_SERVER_STATE_ALLOWED_CIDRS`.
  The list is empty by default.

Add a host that is no storage node in the inventory, for example in the `host_vars` of the NFS server:

```yaml
SVC_STORAGE_NFS_SERVER_STATE_ALLOWED_CIDRS:
  - 203.0.113.7
  - 198.51.100.0/24
```

An entry is an IPv4 or IPv6 address, or a network without host bits.
The deploy stops before it changes the server when an entry is something else, or when it names every host (`*`, `0.0.0.0/0`, `::/0`).
An admitted address mounts the state path with root rights, so list single addresses where possible.

The Ansible controller mounts the state path too.
When it is no storage node, such as a workstation, add its address to the list; the deploy stops with the address it found when the list does not cover it.
The check reads the address on the controller.
A controller behind NAT reaches the server from another address, so its list holds both.

A storage node keeps its containers and guests away from the server, see [svc-storage-nfs-client](../svc-storage-nfs-client/README.md).
No role does that on another admitted host: every container and guest on it, and every host behind the same NAT address, reaches the server as that host does.
Admit a host only when you trust everything that runs there, or deploy from a storage node.
