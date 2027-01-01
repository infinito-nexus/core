# Kata & gVisor

## Description

[Kata Containers](https://katacontainers.io/) is an OCI container runtime that starts each container inside a lightweight virtual machine with its own kernel instead of sharing the host kernel. [gVisor](https://gvisor.dev/) is a second isolating runtime, shipped as the single `runsc` binary, that intercepts container syscalls in a userspace kernel and runs without hardware virtualization.

## Overview

This role provisions the isolating runtime layer of a container host. It installs the pinned gVisor binary, then re-runs the daemon configuration of the container role so the freshly installed runtime is registered and the daemon is restarted onto it. In swarm mode it additionally labels the node as sandbox-isolating, which is the placement constraint that keeps sandboxed workloads off nodes that still default to the shared kernel.

## Features

- **gVisor runtime:** The pinned `runsc` release is fetched to `/usr/local/bin/runsc` and compared with the SHA-512 sum that `meta/services.yml` holds for the program and the processor below `kata.gvisor`. A program without such a sum stops the deploy before anything is loaded. A new version needs new sums: load each program and its `.sha512` file once, compare the two and write the sum down. gVisor publishes the single programs at one address, so `kata.gvisor.sources` holds one entry. A download that stays below `kata.gvisor.download.bytes_per_second` for `kata.gvisor.download.seconds` is broken off and started again, up to `kata.gvisor.download.rounds` times. The Kata shim is taken from the host as it is; the role does not install it.
- **Runtime probing:** The container role checks every host for `/dev/kvm`, for the Kata shim binary and for docker-in-docker, and publishes the resulting choice between `kata` and `runsc` as `SANDBOX_RUNTIME`.
- **Memory limits under systemd:** When the container daemon uses the `systemd` cgroup driver, `runsc` is registered with `--systemd-cgroup`. Without it gVisor reads the systemd-style cgroup path as unlimited and sizes each sandbox at the host's whole RAM, so a container's `mem_limit` no longer holds.
- **Daemon registration:** Only runtimes whose binary is present are written to the daemon configuration, on a bare host and inside docker-in-docker alike. A daemon pointed at an absent runtime path refuses to start, so this role installs first and re-renders the configuration afterwards.
- **Swarm default runtime:** `docker stack deploy` drops the per-service `runtime:` key, so a swarm worker carries the sandbox as its daemon-wide `default-runtime` instead. The swarm managers keep the shared kernel for the platform's own services.
- **Node labelling:** In swarm mode the node is labelled `kata-capable=true`, and sandboxed services are constrained to that label. A deploy without a single such node is refused rather than left pending.
- **Runtime pinning:** In compose mode Hermes Agent and OpenClaw pin `SANDBOX_RUNTIME` on their service directly.
- **Kubernetes:** This role leaves the container daemon alone there, because no app runs in it. [k3s](../svc-k3s-member/README.md) installs the same release on each of its servers and offers it as the RuntimeClass `SANDBOX_RUNTIME`, once an app of the cluster needs it.
