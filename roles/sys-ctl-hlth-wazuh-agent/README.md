# Wazuh Agent Health Check

## Description

[Wazuh](https://wazuh.com/) is a security platform. An agent on each host sends what happens there to a manager, and an indexer keeps the findings.

## Overview

This role checks Wazuh without depending on it. A timer of the host looks every 15 minutes whether Wazuh still watches, and [sys-ctl-alm-compose](../sys-ctl-alm-compose/README.md) sends the alarm. So somebody hears of it when the manager, its indexer or an agent is down.

`sys-svc-wazuh-agent` includes the role on every host it gives an agent and on the host of the manager. A host that loses its agent loses the check too. A deploy stops all timers while it runs and does not start the check itself. It starts them again before the agents join, so an agent that takes longer than `settle` seconds to restart can raise an alarm. A deploy with `--limit` can raise one too, because the host of the manager goes on to expect the markers of the hosts whose timers are stopped.

Every host sends one marker, `wazuh watches <host>`, through its journal and its own agent, and then looks at itself:

- The clock is synchronized. No time in Wazuh can be trusted otherwise.
- The units of the agent are active.
- `wazuh-agentd` and `wazuh-logcollector` run. Their unit stays active when they die.
- `wazuh-logcollector` is not frozen while the agent is online.

The host of the manager then looks at all others:

- Every process of the manager runs, as `wazuh-manager-control status` lists them.
- The indexer answers.
- The marker of every host in `hosts/` arrived in the current period. This names a host whose agent is down, and a host that is off.

A problem of a process is reported only when a second look after `settle` seconds finds it again. A marker has `grace` seconds from the begin of its period. A host that joined within the period is expected from the next one on. While the operator paused Wazuh, nobody looks for markers.

The alarm comes at most 30 minutes after an outage: the outage can begin right after a check, the next one begins 15 minutes later, and it ends within `grace` seconds.

## Features

- **Independent alarm:** mail and Telegram through `sys-ctl-alm-compose`, also while Wazuh is down.
- **Whole way:** the marker takes the way of every other line, from the journal through the relay and the agent into the index.
- **No secrets in the alarm:** it holds names of hosts, units and processes only.

## Settings

The settings stand under `wazuh-agent.check` in [services.yml](./meta/services.yml). `on_calendar` and `period` belong together: `period` is the number of seconds between two times of `on_calendar`.

## Limits

- When the whole host of the manager is off, its own check is off too. The other hosts then see only themselves.
- A deploy of a new version removes the check while Wazuh is paused. Deploy again once Wazuh is resumed.
- When an agent fails to join, the deploy ends red on that host before it sets up the check. After a first install or a new version the host then has no check until a deploy succeeds. On the host of the manager this means that nobody looks for the markers of the others.
- The host of the manager keeps the check when its agent is switched off. When Wazuh then leaves the inventory, the check raises an alarm every 15 minutes until a new version is deployed.
- A lasting outage raises an alarm every 15 minutes, because `sys-ctl-alm-compose` does not hold back a repeated one.

## Further Resources

- [Wazuh agent](https://github.com/wazuh/wazuh/blob/v5.0.0/docs/ref/modules/client/README.md)
- [Systemd timers](https://www.freedesktop.org/software/systemd/man/systemd.timer.html)
