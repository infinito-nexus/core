# Matterbridge

## Description

[Matterbridge](https://github.com/matterbridge-org/matterbridge) is a program that carries messages between chat systems. It signs in to each chat with an account of its own, reads the channels it is told to connect and writes each message into the channel on the other side.

## Overview

This role connects chosen channels of the platform's Mattermost with chosen rooms of its Matrix homeserver, in Compose and in Swarm. It creates one account for the bridge in each chat, writes the configuration and runs one container. The role has no web page, no domain and no sign-in for people.

Nothing is bridged by default. Deploy `web-app-mattermost` and `web-app-matrix` on the same host and name the pairs in the inventory:

```yaml
applications:
  svc-net-matterbridge:
    services:
      matterbridge:
        channels:
          - mattermost: town-square
            matrix: lobby
```

`mattermost` is the name of a channel in the team `main`, as it stands in the address of the channel. `matrix` is the part of a room address between `#` and the colon. Deploy the role again after a change of the list.

The bridge is called `matterbridge-bot` in both chats. The deploy stops when a person already has this name. Give the bridge another one then, also when another bot has it, because the deploy takes over a bot of this name. It needs small letters and a hyphen, because people who sign in through Keycloak cannot have such a name:

```yaml
users:
  matterbridge-bot:
    username: channel-bridge
```

## Features

- **Both directions:** A message written in one chat stands in the other shortly after, with the name of its author in front. Edits and deletions are passed on, with the exceptions under [Limits](#limits).
- **Files from Mattermost:** A file up to 1 MB is copied to Matrix. A picture the bridge cannot read, such as an SVG, is left out. A file from Matrix is not copied. At most its name or its caption arrives in Mattermost.
- **Only the listed pairs:** The bridge carries messages between the two channels of a pair and nowhere else. A name can stand in one pair only. Mattermost makes the bridge a member of Town Square and Off-Topic, like everybody in the team.
- **Missing channels:** The deploy creates a listed channel that does not exist yet. It is public in its chat. A created room stays on the homeserver of the platform and is not in the room directory, so people join it by its address. A public channel or room that exists already is used as it is, whoever made it. Check who made a room before you list it, because it receives everything written in the channel.
- **Private channels stay closed:** The deploy never enters a private channel or room by itself. It creates the account of the bridge, stops and names the channel. Let a member invite the account, then deploy again.
- **No encrypted rooms:** The deploy refuses a room that is encrypted end to end.
- **Smallest rights:** Both accounts are ordinary bot accounts and not administrators. The deploy refuses a name that already belongs to a person.
- **No calls to everybody:** `@all`, `@channel` and `@here` from Matrix arrive in Mattermost as plain text and notify nobody. A mention of one person still notifies this person.
- **Confined container:** The container runs without root and without capabilities, on a read-only file system. It publishes no port and keeps no data.

## What happens to bridged messages

A bridged message leaves the chat it was written in. Tell the members of a channel before you connect it.

- **Rights of the other side:** Everybody who can read the channel on the other side can read the message there. The rights, guests and retention rules of the first chat do not apply to the copy.
- **Private channels:** Once a member lets the bridge into a private channel, everything written there from then on is copied to the other side. Files from Mattermost are copied too, and so is an older message when somebody edits it. If the other side is public, the private channel is public too. To stop it, take the pair out of the list, deploy again, and then remove the account of the bridge from the channel. Keep this order: the bridge cannot start while a listed channel is closed to it, and then no pair works.
- **Encrypted rooms:** The bridge reads and writes plain text. If a bridged room is encrypted later, the bridge can no longer read it, but it still writes the messages from Mattermost into it in plain text. Take the pair out of the list then.
- **Federated guests:** A room that existed before may be open to other Matrix servers. Messages from Mattermost are then sent to these servers as well.
- **Deletion:** A deletion is passed on as a request, and only while the bridge remembers the message. A copy that a person, a server or a backup has already kept stays there.
- **Names:** The name of the author is copied with every message. From Matrix it is the full address, such as `@alice:example.org`. It is plain text in front of a message of the bridge and no proof of who wrote it.

## Limits

- The bridge remembers the last 5000 messages of each pair, and only until it starts again. After that a deletion is not passed on, and an edit arrives as a second message.
- A deletion in Mattermost is not passed on when the message has a file or a reaction. An edit is not passed on when the message has a reaction, and it copies a file once more.
- The copies belong to the account of the bridge. Ask a moderator of the other side to delete one that stayed.
- An answer arrives as an ordinary message. From Matrix it has `[thread]:` after the name of the author.
- A text with a file stands twice in Matrix, once by itself and once in front of the file.
- A file over 1 MB is not copied. Matrix gets a line that names the file if the message has a text.
- Direct messages cannot be bridged. Messages of a Matrix account with a backtick in its name are left out.
- Taking a pair out of the list and deploying again stops the bridging. The account of the bridge stays a member of both channels until you remove it there.
- The health check shows that the program runs. When a chat refuses the account at the start, the program ends and starts again.

## Developer notes

- The bridge runs with exactly one replica. A second one would carry every message twice.
- Upstream has no release yet, so the image is pinned to the tag of one commit.
- The Matrix side uses the proxy address of the configuration only to fetch files. Files from Matrix are not copied, so the address leads nowhere.
- The container start prints the command with its filter, so the test of the log counts only the lines of the bridge itself.
- Synapse limits how fast an account may write, and the bridge loses a message that is refused. The deploy lifts the limit for the account of the bridge only.

## Further resources

- [Matterbridge on GitHub](https://github.com/matterbridge-org/matterbridge)
- [Bridges for Mattermost on matrix.org](https://matrix.org/ecosystem/bridges/mattermost/)
