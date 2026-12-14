# Journalctl

This Ansible role manages the configuration of `systemd-journald` on target hosts.

## Description

Configures `systemd-journald` on every server: persistent storage, a disk cap, a retention upper bound and a rate limit. Docker's own log rate limit belongs to [sys-svc-container](../sys-svc-container/README.md). The host journal is the forensic record of events that create no Wazuh alert.

## Overview

`journald.conf` sets, on every host that runs the role, each value overridable per host under `services.svc-journalctl` in [meta/services.yml](meta/services.yml) (`system_max_use_percent`, `system_keep_free`, `max_retention_sec`, `rate_limit.interval_sec`, `rate_limit.burst`):

| Setting | Value | Reason |
|---|---|---|
| `Storage` | `persistent` | The journal must survive reboots; `auto` depends on whether `/var/log/journal` happens to exist. |
| `SystemMaxUse` | `system_max_use_percent` of the journal's filesystem, 2 % by default | Without it journald falls back to 10 % capped at 4 GiB regardless of the host. The role measures the filesystem holding `/var/log/journal` (its parent before the directory exists) at every deploy with `df` and writes the share in MiB. |
| `SystemKeepFree` | `15%` | journald gives way before the disk fills (upstream default, stated explicitly). |
| `MaxRetentionSec` | `604800` (7 days) | Upper bound for data minimisation; not a guarantee (see the forensic window). |
| `RateLimitIntervalSec` / `RateLimitBurst` | `30s` / `10000` | Per-unit limit of every unit without its own (upstream defaults, stated explicitly). |

A change restarts `systemd-journald`.

These settings apply to every host that runs the role, not only to hosts with Wazuh.

**Forensic window.** With a disk cap, the window is min(`MaxRetentionSec`, `SystemMaxUse` ÷ daily volume on disk). In dev, measured before the load tests of step 2.5 (the `only-future-events` probe added about 20,400 test lines afterwards), the last 24 hours held 27,885 entries, 34.5 MB uncompressed (`journalctl --since -24h -o export | wc -c`), and the journal file grew about 26 MB per day on disk (`journalctl --disk-usage`), so the 7-day bound decides on any journal filesystem of about 9.1 GB or more (7 × 26 MB is 2 % of it). On a production host the cap cuts the window below 7 days once the daily volume exceeds `SystemMaxUse` ÷ 7, for example about 290 MB per day on a 100 GB filesystem at 2 %. The window is therefore **up to 7 days, best effort**: nothing reserves the disk space, and a host's volume decides. Measure a host with the two commands above.

## Features

- **Persistent, capped journal:** survives reboots, at most `system_max_use_percent` (2 %) of its filesystem, entries kept up to 7 days.
- **Visible loss:** every suppression (`Suppressed N messages from <unit>`) becomes a Wazuh alert, rule `100140` at level 7, where the agent runs.
- Integration with `sys-ctl-hlth-journalctl` for downstream monitoring

## Usage

```yaml
- hosts: all
  roles:
    - role: sys-svc-journalctl
```
