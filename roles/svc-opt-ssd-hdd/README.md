# Storage Optimizer

## Description

This role optimizes storage allocation for Docker volumes by migrating volumes between SSD (rapid storage) and HDD (mass storage) based on container image types. It creates symbolic links to maintain consistent storage paths after migration.

## Overview

The role performs the following tasks:

- Migrates Docker volumes with database workloads to rapid storage (SSD) for improved performance.
- Moves non-database Docker volumes to mass storage (HDD) to optimize storage usage.
- Stops each application once, moves all its volumes, and starts it once.
- Creates symbolic links to preserve consistent file paths.

An application is every running container of one Compose project. Projects that share a volume are moved together.

## Purpose

The primary purpose of this role is to enhance system performance by ensuring that Docker volumes are stored on the most appropriate storage medium, optimizing both speed and capacity.

## Features

- **Dynamic Volume Migration:** Moves Docker volumes based on container image types.
- **Symbolic Link Creation:** Maintains consistent access paths after migration.
- **One Stop per Application:** Keeps an application stopped while its volumes are copied and compared, so no container writes between two moves.
- **Return to the Old Copy:** Starts the application on its old, complete volumes when a move fails.
- **Compared before Deleted:** Deletes an old copy only after the new one matched it file by file and the application was started.
- **Performance Optimization:** Improves overall system performance by leveraging appropriate storage media.

## Before the first run

- Mount both disks first. A path without a disk is created as a folder on the system disk.
- The target disk needs room for a full copy of each volume. Without it, the application is down for the length of the attempt and then returns to its old copy.
- The file system that holds the Docker volumes has to support the exchange of two names in one step, as ext4, XFS and Btrfs do.
- `rsync` has to be installed, and Linux 5.8 or newer. An older kernel does not report a write error that comes late.
- Do not use a FUSE pool such as mergerfs as a target disk. It does not report a late write error either, and the old copy would be deleted.
- No other process may mount a volume's folder by its path, and no second Docker on the same host, such as Docker in Docker, may use a volume of the same name. The script finds this only after the stop, and then starts the application again on its old copy, on every run.

## Interrupted moves

The script leaves with an error whenever it did not move everything. This is what an application runs on afterwards:

| Interrupted | By an error or by stopping the service | By a kill or a power loss |
| --- | --- | --- |
| Before the application is stopped | Still running on the old copy | Still running on the old copy |
| While it is stopped | Started again on the old copy | Stopped, old copy complete |
| While a volume is copied or compared | Started again on the old copy, the half copy is deleted | Stopped, old copy complete |
| While the volumes are switched | Started again on the old copy, all volumes switched back, the new folders stay | Stopped, each volume on a complete copy, old or new |
| While it is started | Started on the new copy, with new tries for almost four minutes, old copy kept if they all fail | Stopped or running on the new copy, old copy kept |
| While the old copy is deleted | Running on the new copy | Running on the new copy |

After a kill or a power loss, start the application yourself. The next run replaces a half copy.

- **`_data.previous`** beside a volume's `_data` link is an old copy that was not deleted. Each run names it. Delete it once the application works.
- **A new folder that stays** on the target disk can hold what a container wrote during the switch, or the last copy of a volume that somebody deleted meanwhile. The script names it.
- **"Not moved, and not stopped"** gives the reason: a folder is in the way on the target disk, a disk is mounted inside a volume, or a container was started with `--rm` and would be deleted by a stop. The application keeps running. Compare that folder with the volume before you delete it.
