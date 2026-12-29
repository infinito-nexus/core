# sys-service-terminator

## Description

Runs a collected list of systemd services at the **end of a play**.
This is useful for services where flush/restart is suppressed during setup,
but should be started once everything they depend on is ready.

## Overview

This role runs a collected list of systemd services at the end of a play.

## Features

- **Automated provisioning:** Configured by Ansible without manual steps.

## How it works

- Consumes `system_service_run_list` (created by `sys-service` when `system_service_force_flush_final=true`).
- Enables and starts/restarts each service.
- Awaits each unit of `system_service_run_detached_list` it started later instead: such a unit is a `Type=exec` unit, whose start returns once its `ExecStartPre` steps passed and its main process runs, so the CLI tests run while it runs. `tasks/03_await.yml`, which the destructor includes after the CLI tests and before the timers unlock, also when a step before it failed, waits until every such unit ended, shows the diagnostics of each that did not end with `Result=success`, and fails the deploy with their names.
- Leaves the units of `system_service_run_detached_list` out when `DEPLOY_RUNS_DETACHED_SERVICES` is false: another job of the same test row makes the same deploy, runs them and awaits them.
- Shows diagnostics (`systemctl status`, `journalctl -xeu`) on failure.

## Variables

- `system_service_run_list` (list): list of systemd unit names to run
- `system_service_run_once_list` (list): units of that list that run once and fail on their first failure, set by `sys-service` for `system_service_run_once=true`
- `system_service_run_detached_list` (list): units of that list whose run goes on after their start and is awaited after the CLI tests, set by `sys-service` for `system_service_run_detached=true`
- `SYS_SERVICE_RUNNER_RETRIES` (int): retries of every other unit
- `SYS_SERVICE_RUNNER_DETACHED_TIME` (int): seconds the await waits for a detached unit to end before it fails
- `SYS_SERVICE_RUNNER_STATE` (string): desired state (`started`, `restarted`, ...)  

## Further Resources

- <https://www.freedesktop.org/software/systemd/man/systemctl.html>
