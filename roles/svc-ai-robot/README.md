# Robot Platform

## Description

[Hermes Agent](https://hermes-agent.nousresearch.com/) is an autonomous agent runtime. This role runs it in embodied mode: on a machine that is dedicated to it, with direct access to the hardware of that machine. Where the container roles put a kernel boundary between the agent and its host, here the boundary is the device itself.

> **⚠️ Hardware safety is yours, not the platform's.** An agent driving motors, actuators or relays can cause physical harm. Emergency stop, current and motion limits, and fail-safe wiring are out of this platform's scope and are not enforced by this role. Provide them yourself before granting access to anything that moves.

## Overview

Adding this role to a device switches the agent from isolated to embodied. The agent then receives exactly the devices listed in `ROBOT_DEVICE_ALLOWLIST` and nothing else: the container is not privileged, so a device that is not on the list is not reachable, and a lint keeps it that way. A directory entry such as `/dev/snd` passes every node in it when the container is created, so a sound card whose number moves (`controlC2` today, `controlC3` after a replug) needs no inventory change. A path on `ROBOT_DEVICE_ALLOWLIST` must exist, because Docker refuses to create or start the agent while it is missing; a device that comes and goes, such as a USB camera, belongs in `ROBOT_DEVICE_HOTPLUG` instead (see [Hotplug Devices](#hotplug-devices)). How far the agent is isolated from the rest of the device follows the isolation flavor below.

## Isolation Flavors

`services.robot.isolation` picks the flavor, ordered from strictest to weakest in `ROBOT_ISOLATION_FLAVORS`; the default is the strictest, `incus-vm`, and a lint keeps it so.

| Flavor | Where the agent runs | Next to other web apps |
|---|---|---|
| `incus-vm` | In an Incus virtual machine with its own kernel, declared in `services.incus.instances` of `svc-virt-incus` | Admitted |
| `kata` | In its container under the Kata runtime on the host, with the allowlisted devices | Admitted |
| `incus-container` | In an unprivileged Incus system container, declared like the VM | Admitted |
| `docker` | In a plain container on a dedicated device | Refused |

For both Incus flavors the agent's host is its own inventory host, named like the instance, with `ansible_connection: community.general.incus`, `ansible_incus_project: home-<name>` and `ROBOT_PARENT_HOST` naming the Incus host. The matrix variants pin `docker`, because the CI runner hosts no nested instance.

The controller needs the `community.general` collection and an `incus` client whose remote reaches the parent host: either the controller is the Incus host, or `incus remote add <parent> https://<parent>:<port>` with a trusted client certificate, and `ansible_incus_remote: <parent>` on the instance host. The connection plugin runs `incus exec` through that remote, so it acts as an unrestricted client of the parent.

Example, not a default: a Raspberry Pi 5 whose agent needs the GPU picks `incus-container`, because `/dev/dri` cannot be passed into a virtual machine.

The `kata` flavor passes devices into a lightweight VM, not a namespace: whether a host character device works inside depends on the Kata guest kernel and the device, and is not verified for every device on the allowlist. The CLI test proves each allowlisted device inside the agent container; an agent whose devices fail there picks `incus-container`.

**Migration:** the default changed from a plain container to `incus-vm`. An inventory that ran an embodied agent before keeps its behaviour with `applications.svc-ai-robot.services.robot.isolation: docker`; the admission guard names that key when it refuses an Incus flavor.

## Hotplug Devices

`ROBOT_DEVICE_HOTPLUG` lists device classes from `ROBOT_HOTPLUG_CLASSES` in `vars/main.yml`; `video4linux` holds the USB cameras (`/dev/video*`, major 81, on the USB bus) and `sound` the USB sound cards such as a camera's microphone (`/dev/snd/*`, major 116, on the USB bus; built-in HDMI cards and `/dev/snd/timer` stay on `ROBOT_DEVICE_ALLOWLIST`). The class definition lives in the role, so an inventory can pick a class but never widen one.

- The compose wrapper resolves the classes each time it runs: it grants the agent every node that exists right then as a character device (never a symlink) of the class's major number on the class's bus, and nothing else.
- A camera that is absent when the agent is created leaves it started without the camera, instead of blocking the start.
- A camera plugged in later reaches the agent only after it is recreated (`compose up -d` in the agent's project directory); a restart keeps the old device list.
- The soft repair recreates an exited or unhealthy agent instead of restarting it, so an agent that a reboot left exited because its camera was gone comes back with the devices present now.
- The `kata` flavor refuses hotplug classes: a host node passed by major and minor number has no driver in the Kata guest.

`ROBOT_DEVICE_ALLOWLIST` may stay empty when `ROBOT_DEVICE_HOTPLUG` is set.

### Camera and Microphone

`video4linux` and `sound` let the agent record pictures and audio of whoever is near the device. Under the GDPR that is processing of personal data, and the operator of the device is responsible for it: inform the people in range, and get their consent or name another legal basis before you enable either class. The role sets no indicator light and asks no one: it grants the devices and nothing more. Leave a class off `ROBOT_DEVICE_HOTPLUG` and its nodes never reach the agent.

## Admission Guard

`tasks/utils/admit.yml` refuses, before the agent deploys:

- an empty `ROBOT_DEVICE_ALLOWLIST` together with an empty `ROBOT_DEVICE_HOTPLUG`;
- a hotplug class outside `ROBOT_HOTPLUG_CLASSES`, and any hotplug class in the `kata` flavor;
- a swarm of more than one node;
- a flavor outside `ROBOT_ISOLATION_FLAVORS`;
- every flavor but `kata` on a host that also runs another `web-app-*`; for an Incus flavor that host is the instance, so web apps on the Incus host itself stay allowed;
- the `kata` flavor without `svc-virt-kata` in the host's groups and `SANDBOX_RUNTIME` `kata`;
- an Incus flavor whose host is not reached through `community.general.incus`, whose `ROBOT_PARENT_HOST` is unknown or does not carry `svc-virt-incus`, or whose parent declares no instance of the matching type (`virtual-machine` for `incus-vm`, `container` for `incus-container`).

The guard publishes the flavor as `ROBOT_ISOLATION` to the agent role, which keeps `runtime: kata` next to the allowlisted devices in the `kata` flavor.

Because that grant is irreversible once the container starts, the checks run inside the agent role before it deploys, not afterwards in this role: the agent is a shared service, so the service loader brings it up in the constructor stage while `svc-ai` roles only run at the following step. A check placed here would sit behind the deployment it exists to prevent.

Which agent embodies the device follows from the deployment itself: whichever of Hermes Agent and OpenClaw is present is the one that runs, and Hermes Agent wins if both are. A device with neither aborts instead of deploying an empty robot.

## Blast radius

The agent can do anything the granted devices allow. A GPIO or I2C grant means it can drive whatever is wired to those pins; a video grant means it can watch the room; a serial grant means it can talk to whatever sits on the bus. The allowlist is the entire boundary, which is why an empty one is refused; in every flavor but `kata` the device or Incus instance must also be dedicated, single-tenant and network-segmented.

## Features

- **Declared hardware access:** Every device the agent may drive is listed by the operator and bound into the container; an empty list is refused rather than silently treated as deny-all-but-deployable.
- **Strictest isolation by default:** The agent runs in an Incus VM unless the inventory picks a weaker flavor, and only the `docker` flavor needs a device of its own.
- **Dedicated-device guard:** In the `docker` flavor, deployment aborts when another application shares the host; in every flavor it aborts when the device is part of a multi-node swarm, naming the offender.
- **Checks precede the grant:** The admission checks run inside the agent role before it deploys, so a refusal prevents the embodied container rather than following it.
- **Selectable agent:** Whichever agent role the deployment carries embodies the device, Hermes Agent taking precedence; the matrix deploys both so neither path rots.
- **Agent reuse:** The embodied deployment is the agent role itself, so image, configuration and model routing stay identical to the isolated deployments.
