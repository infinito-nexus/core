# Collabora

## Description

[Collabora Online](https://www.collaboraonline.com/code/) is an office suite for the browser, built on LibreOffice.
Several people can edit the same text document, spreadsheet or presentation at the same time.
CODE is its development edition.

## Overview

This role deploys Collabora Online (CODE) in Docker and enables real-time, in-browser document editing for Nextcloud.

- **Dockerized Collabora CODE:** Uses the official `collabora/code` image.
- **NGINX Reverse Proxy:** Configures a public-facing proxy with TLS termination and WebSocket support for `/cool/` paths.
- **Docker Network Management:** Creates an isolated subnet for Collabora and connects containers securely.
- **Environment Configuration:** Generates a `.env` file that names the Nextcloud origin as the only allowed WOPI host (`aliasgroup1`) and passes the extra parameters to coolwsd.

## Features

- **Dedicated Network:** Collabora gets a Docker network of its own.
- **WebSocket Proxy:** The NGINX configuration upgrades WebSocket connections and gives pages long timeouts.
- **Customizable:** Ansible variables set domain names and ports.
- **TLS Termination:** The proxy terminates TLS.
- **Automatic Updates:** Changes reload NGINX and recreate the Docker Compose stack.
- **Document Jails:** In compose mode the container runs under the seccomp profile Collabora ships and, where the kernel lets it, without any capability.
- **No root under Kubernetes:** Collabora runs as the user of its image, without added rights and with the standard seccomp filter of the cluster. It then separates its documents with [Landlock](https://docs.kernel.org/userspace-api/landlock.html), and does not start on a server whose kernel lacks it. Kubernetes is not enabled for this role yet.

## Developer Notes

### Document isolation

coolwsd puts every open document into a jail of its own and takes the first way the container permits: a mount namespace, a chroot built by the `coolforkit-caps` helper, or Landlock.
The log line `Using Mount Namespaces: true` names the first way, `Launching forkit process: /usr/bin/coolforkit-caps` the second and `Landlock jail successfully created` the third.

In compose mode the container runs under Collabora's own seccomp profile, which permits the system calls of the mount namespace.
`apparmor=unconfined` is set, because Docker's own AppArmor profile refuses the mounts of the jail.

The mount namespace needs an unprivileged user namespace.
In compose mode, where the kernel of the host grants one, the container holds no capability and runs with `no-new-privileges`.
The role reads the kernel parameters of the host. One of these values forbids the namespace:

- `kernel.apparmor_restrict_unprivileged_userns = 1`, the default of Ubuntu 24.04
- `kernel.unprivileged_userns_clone = 0`
- `user.max_user_namespaces = 0`

There the container keeps four capabilities for the chroot and runs without `no-new-privileges`, which would refuse to start the helper.
Whoever changes one of these parameters MUST deploy the role again.

In swarm mode `docker stack deploy` prints `Ignoring unsupported options: security_opt`, so neither the profile nor `no-new-privileges` applies and Docker's default profiles are in force.
The container always keeps the four capabilities there:

- `SYS_ADMIN` opens `unshare` and `mount`. Without it every jail is built by copying files.
- `SYS_CHROOT`, `CHOWN` and `FOWNER` start the chroot helper. Without one of them the host falls back to Landlock where it needs the chroot.
- In swarm mode the mount namespace needs `SYS_CHROOT` too. Without it no document opens there.

| User namespace | AppArmor | Compose | Swarm |
|---|---|---|---|
| granted | no | mount namespace | mount namespace |
| granted | yes | mount namespace | chroot, files copied |
| forbidden | no | chroot | chroot |
| forbidden | yes, such as Ubuntu 24.04 | chroot | chroot, files copied |

### Seccomp profile

The role holds no copy of the profile.
In compose mode it downloads the file from the [Collabora repository](https://github.com/CollaboraOnline/online.mirror) at the tag of the pinned image and checks it against `seccomp_sha256`, which stands beside the image version in [services.yml](meta/services.yml).
A deploy stops when the digest does not match.
Whoever changes the image version MUST set `seccomp_sha256` to the digest of the profile of the new tag. `make test-external` compares the two.
The name of the file on the host carries the tag and the digest, so the profile of every new tag is downloaded and checked, and another profile recreates the container.

The profile is under the [Mozilla Public License 2.0](https://mozilla.org/MPL/2.0/), copyright the Collabora Online contributors.
It builds on Docker's default profile, which is under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0), copyright Docker, Inc.
The Infinito.Nexus Community License does not cover it.

## Further Resources

- [Official Collabora CODE website](https://www.collaboraonline.com/code/)
- [Collabora CODE Docker image documentation](https://www.collaboraoffice.com/docs/sdk/docs/installation/CODE_Docker_image.html)
- [Docker documentation on seccomp profiles](https://docs.docker.com/engine/security/seccomp/)
