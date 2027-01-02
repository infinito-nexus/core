# Cleanup Backups Service

## Description

This role automates the cleanup of old backups by executing a Python script that deletes outdated backup versions based on disk usage thresholds. It ensures that backup storage does not exceed a defined usage percentage.

## Overview

Optimized for effective disk space management, this role:

- Installs required packages (e.g. [lsof](https://en.wikipedia.org/wiki/Lsof) and [psutil](https://pypi.org/project/psutil/)) using pacman.
- Creates a directory for storing cleanup scripts.
- Deploys a Python script that deletes old backup directories when disk usage is too high.
- Configures a systemd service to run the cleanup script, with notifications via [sys-ctl-alm-compose](../sys-ctl-alm-compose/README.md).

## Purpose

The primary purpose of this role is to maintain optimal backup storage by automatically removing outdated backup versions when disk usage exceeds a specified threshold.

## Features

- **Automated Cleanup:** Executes a Python script to delete old backups.
- **Threshold-Based Deletion:** Removes backups based on disk usage percentage.
- **Keeps What a Restore Needs:** Never deletes the newest version of a repository or a folder that is in use. When the `manifest.json` of the newest version names a part as `failed`, the newest version without a failed part stays too. A version whose manifest has no such field counts as whole when it carries the stamp `directory_stemp.json`. For versions whose manifest has that field, no other version is deleted in place of one that stays: a file `.spared-<inode>` marks it, and it no longer counts, so the disk may stay fuller than the limit by its size. The run then names it. That ends at `services.bkps.maximum_percent_with_spared` in `meta/services.yml`, or at the limit itself when that is higher: above it older versions go as before, because a backup needs free room as well. A version that cannot be marked, as on a file system without hard links, is named and stays aside for that run only, so the next run above the limit decides about it anew. Once nothing protects it any more, the next run above the limit deletes it first.
- **Systemd Integration:** Configures a systemd service to run cleanup tasks.
- **Dependency Integration:** Works in conjunction with related roles for comprehensive backup management.

## Other Resources

- <https://stackoverflow.com/questions/48929553/get-hard-disk-size-in-python>
