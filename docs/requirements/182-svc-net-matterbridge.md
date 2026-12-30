# 182 - svc-net-matterbridge: Channel Bridge between Matrix and Mattermost

A community that sits in Matrix and in Mattermost needs this role, because today every message has to be typed twice. The role carries the messages of chosen channels from one chat to the other and shows who wrote them. An administrator names the channel pairs in the inventory, and nothing is bridged until a pair is named.

## User Story

As an administrator of a community that uses Matrix and Mattermost, I want to connect single channels of both chats by a short list in the inventory, so that people read and answer each other without a second account and without typing a message twice.

## Context

Every decision below is a proposal of the agent that wrote this requirement. Nobody has confirmed one yet.

[42wim/matterbridge](https://github.com/42wim/matterbridge) (Apache-2.0) made its last release v1.26.0 on 2023-01-29 and its last commit on 2024-08-27. The community fork [matterbridge-org/matterbridge](https://github.com/matterbridge-org/matterbridge) carries the work on, publishes an image for amd64 and arm64 for each commit it builds, and puts the program under AGPL-3.0. It has no release of its own yet. The Matrix bridges for Mattermost that [matrix.org](https://matrix.org/ecosystem/bridges/mattermost/) lists are both marked as beta, and one of them is archived.

## Decisions

| # | Proposal | Reason |
|---|---|---|
| 1 | The role runs the community fork, not the project of 42wim. | The original is not cared for. The fork has commits of December 2026. |
| 2 | The image is pinned to the tag of one commit, `sha-4441f5a`. | The fork has no release, and `latest` moves. |
| 3 | The role is named `svc-net-matterbridge`. | It is a network service without a web page, like its neighbours `svc-net-*`. |
| 4 | The list is `services.matterbridge.channels`. An entry has the key `mattermost` with a channel name of the team of the platform and the key `matrix` with the local part of a room address on the homeserver of the platform. It is empty by default. | Two names per pair are enough. No domain has to be written, and no foreign server can be named by mistake. |
| 5 | An empty list runs the bridge without a pair. | The program refuses to start without a gateway. A gateway that holds only the local health endpoint keeps one path for both cases, and removing the last pair stops the bridging. |
| 6 | The deploy creates one bot account in each chat as soon as a pair is named. Neither is an administrator, and the deploy refuses a Mattermost bot with more rights than an ordinary member. | The smallest rights that work: read and write in the channels the bot is a member of. |
| 7 | The bot is called `matterbridge-bot`. The deploy refuses a bot name without a hyphen, and it stops when the name already belongs to somebody else. | Keycloak accepts no hyphen in a username, so nobody gets the name later. The deploy never takes over the account of a person. |
| 8 | The deploy creates a listed channel or room that does not exist, as a public one. The room stays on the homeserver of the platform. | The bridge ends when a channel is missing. A message must not reach foreign servers by default. |
| 9 | The deploy never adds the bot to a private channel or room. A member invites the bot first, else the deploy stops and says so. | Bridging a private channel needs the consent of its members. |
| 10 | The deploy refuses a room that is encrypted end to end, and the bot leaves it. | The bridge could not read it and would write into it in plain text. |
| 11 | The name of the author stands in front of the message. The bot does not take the name or the picture of the author. | Setting another name in Mattermost needs a right for all bots of the server. |
| 12 | Files up to 1 MB are copied from Mattermost to Matrix. A file from Matrix is not copied. | The bridge does as little as possible for people of other servers. Files from Matrix can be added later. |
| 13 | A call to everybody from Matrix, such as `@all`, does not notify in Mattermost. A mention of one person does. | A guest in Matrix must not wake a whole Mattermost team. |
| 14 | The Matrix account of the bridge is free of the message limit of Synapse. | The bridge loses a message that Synapse refuses, and a busy channel exceeds the limit. |
| 15 | The bridge calls both chats at their public addresses. The deploy calls them from inside their containers. | One way for compose, swarm, clearnet and Tor. |
| 16 | The bridge runs with one replica, and an update stops the old container first. | A second program would carry every message twice. |
| 17 | The bridge is not a shared service. | It has to be deployed after both chats. |
| 18 | The container log never holds a token. | Whoever may read the log must not be able to write as the bot. |
| 19 | The role has no volume and no backup of its own. | The bridge keeps nothing. Accounts and messages are in the databases of the chats, which are in the backup. |
| 20 | The role has no dashboard tile, no logout and no content security policy. | It has no web page, no domain and no sign-in for people. |

## Acceptance Criteria

### Role

- [ ] The role `svc-net-matterbridge` exists with the files a `svc-*` role needs, and `make test-lint`, `make test-unit-python` and `make test-integration` report no new failure.
- [ ] The rendered compose file starts the pinned image, and the container becomes healthy with an empty channel list.
- [ ] The program ends when a chat refuses its token at the start, so it never reports to be healthy with a dead account.
- [ ] The container runs without root, without capabilities and with a read-only root file system.
- [ ] No published port and no domain belong to the role.
- [ ] The role deploys in compose and in swarm.
- [ ] The bridge connects two chats that are served on Tor.

### Accounts

- [ ] A deploy creates one bot account in Mattermost and one in Matrix. Neither has an administrator right.
- [ ] A second deploy keeps both accounts and both tokens and does not restart the bridge.
- [ ] The deploy stops without a change in either chat when the name of the bot belongs to a person in one of them.
- [ ] The deploy refuses a bot name that a person could have.
- [ ] The container log holds no token and no password.

### Channels

- [ ] The default configuration names no channel.
- [ ] A listed channel or room that does not exist is there after the deploy.
- [ ] The deploy stops with a message that names the pair when the bot may not enter a private channel or room.
- [ ] The deploy stops with a message that names the pair when the room is encrypted.
- [ ] The deploy refuses an entry without one of the two names, with an unknown key, or with a channel that is named twice.

### Messages

- [ ] A message written in Mattermost arrives in Matrix with the name of its author.
- [ ] A message written in Matrix arrives in Mattermost with the name of its author.
- [ ] A message in a channel that is not on the list does not arrive on the other side.
- [ ] A message arrives once, and no copy of it comes back to the side it was written on.
- [ ] `@all`, `@channel` and `@here` written in Matrix notify nobody in Mattermost.
- [ ] Twenty-five messages written at once all arrive.
- [ ] A small file from Mattermost arrives in Matrix. A file from Matrix is not fetched.

### Documentation

- [ ] The README of the role says that messages leave their system, and what that means for private channels, encrypted rooms, deletion and the rights of the other side.

## Out of scope

- Other chats than the Matrix and the Mattermost of the platform.
- Direct messages, and rooms that are encrypted end to end.
- Threads. An answer in a thread arrives as an ordinary message.
- Files from Matrix, and files over 1 MB.
- Edits and deletions of messages from before the last start of the bridge.
- Accounts of people mirrored on the other side. The bot writes for them and names the author.
