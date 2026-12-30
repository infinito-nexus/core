# Alarms by Level

## Description

This role passes the alarms of the servers on by mail, Telegram or Matrix, and the settings choose the ways for each level.
[Node-RED](../web-app-nodered/README.md) sends the messages to [Telegram](https://core.telegram.org/bots/api) and [Matrix](https://spec.matrix.org/latest/client-server-api/), the server sends the mail itself.

## Overview

Every unit that fails starts [sys-ctl-alm-compose](../sys-ctl-alm-compose/README.md).
While this role is switched on, that unit hands the alarm to one program, which finds the level by the name of the failed unit and uses the ways of that level.
The role is off by default. Without it, that unit sends every alarm by mail and Telegram itself.

## Features

- **Ways per Level:** Each level names its ways, such as Matrix for a failed backup and mail for a cleanup.
- **No Alarm Lost:** When Node-RED does not answer, or a message did not arrive, [the direct mail](../sys-ctl-alm-email/README.md) goes out within seconds. When the mail fails, the alarm goes by the ways that are left.
- **No Alarm Twice:** Each way has one sender. A message whose arrival is unknown is not sent again on the same way.
- **Little Content:** A message holds the level, the name of the unit, the server and the time. The status of the unit stands in the mail only.

## Switching it on

Node-RED has to be deployed. The settings of the inventory:

```yaml
TELEGRAM_BOT_TOKEN: "123456:the-token-of-your-bot"
TELEGRAM_CHAT_ID: "42"
ALARM_MATRIX_URL: https://matrix.example.org
ALARM_MATRIX_TOKEN: "the-access-token-of-the-account"
ALARM_MATRIX_ROOM: "!abc:example.org"

applications:
  sys-ctl-alm-router:
    services:
      router:
        levels:
          critical:
            ways: [mail, telegram, matrix]
          error:
            ways: [matrix]
      nodered:
        syncs:
          alarms:
            enabled: true
```

A way needs all of its settings, and the deployment stops when a level names a way without them.
For Matrix, use an account of its own, invite it to the room and let it join there. The tokens belong into the vault of the inventory.

## Levels

The program looks at the levels in the order of [the settings](./meta/services.yml), and the first one with a fitting pattern counts.
`error` has no patterns and takes every other unit.

| Level | Units |
|---|---|
| `critical` | Backups, a full disk, certificates |
| `warning` | Cleanups, the check of the content policy |
| `info` | The test alarm of each deployment |
| `error` | Everything else |

## What happens to one alarm

| Situation | Result |
|---|---|
| Node-RED sent every message | Nothing more happens. |
| Node-RED does not answer, or a message was refused | The mail goes out, unless the level has sent one already. Node-RED tries a refused message again, so it can arrive later. |
| The arrival of a message is unknown | The mail goes out. The message is not repeated. |
| The mail failed | The alarm goes by the ways its level does not name. When these fail too, the server tries the mail once more. |

The server waits for the answer as long as `answer_seconds` in [the settings](./meta/services.yml) says.
Node-RED forgets an alarm after `keep_days`, and its page of the runs names the unit and the server of every message that waits.
A dry run of the sync sends no message, so every alarm arrives by mail.

## Where the files lie

The rules for Node-RED lie in [files/javascript/sync/alarms](./files/javascript/sync/alarms/index.js) of this role, because the alarms are its task and Node-RED knows no sender by name.

## Further Resources

- [Adding a sync](../web-app-nodered/Sync.md)
