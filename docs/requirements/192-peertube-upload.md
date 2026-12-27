# 192 - PeerTube Upload (proposal)

## User Story

As an operator who publishes films on the platform's PeerTube, I want to replace the file of a film without changing its address and to upload with an account that owns only these films, so that a corrected sentence reaches every page that already embeds the film and the upload tool holds no other right.

## Context (2026-12-24)

- PeerTube 9 replaces the file of a video through `/api/v1/videos/{id}/source/replace-resumable`. `video_file.update.enabled` is `false` upstream, and the server then answers 403 with "Updating the file of an existing video is not allowed on this instance".
- Besides the owner, PeerTube lets an editor of the channel, a moderator and an administrator replace the file.
- The proxy of the role lifted its request limit only for `/api/v1/videos/upload-resumable`. A replacement above 6 MB and an imported user archive above 1 MB ended there with a 413 ([issue 4855](https://github.com/infinito-nexus/core/issues/4855)).
- An environment value wins over the setting an administrator saved in PeerTube, so the inventory decides.
- A technical account of the platform is an entry of the `users` mapping with `accounts: []`: neither Keycloak nor the directory nor a mail provider creates it.

## Decisions

1. **The replacement is a switch of the role and `true` by default** (operator, card of 2026-12-24; [issue 4854](https://github.com/infinito-nexus/core/issues/4854)). The inventory can forbid it.
2. **An upload account that leaves the list is blocked, never deleted** (task of 2026-12-24), so its films stay.
3. **The switch ships first, the accounts follow in a change of their own** (implementing agent, proposal). The task sets a limit of about 150 lines for the accounts, and the smallest complete way is larger.
4. **An upload account follows the pattern of technical accounts** (implementing agent, proposal): the inventory declares it under `users` with `accounts: []` and a pinned password, and the role only names its key, its channel and its storage limit.
5. **The deploy knows its own accounts by a mark in the database of PeerTube** (implementing agent, proposal): `infinito-upload-account` in the column `"user"."pluginAuthExternalId"`, which PeerTube reads only for accounts of a sign-in plugin. The mark stays with the data through a restore or a move to another host. Only a marked account is ever changed or blocked.
6. **An unmarked account counts as the own one only when nobody else can have made it** (implementing agent, proposal): it is a local User, it owns the channel of the list and its stored hash matches the pinned password. A deploy that stops between creating and marking leaves such an account behind.
7. **What PeerTube cannot do, the deploy refuses** (implementing agent, proposal): it names an account whose channel changed in the list, because PeerTube cannot rename a channel, and an account an administrator blocked by hand, because its return is not the deploy's decision.

## Acceptance Criteria

### Replacing a File

- [ ] Without the key in the inventory, an ordinary account replaces the file of its own video with one above the general request limit of the proxy.
- [ ] After the replacement, the number, the UUID and the address of the video are the ones from before.
- [ ] After the replacement, the video plays the new file with its length.
- [ ] With the switch on, another ordinary account gets a 403 for the same video.
- [ ] With `services.peertube.video_file.update.enabled: false`, the server refuses the replacement with a 403 that names the reason.
- [ ] After a refused replacement, the video plays the file from before.
- [ ] The proxy gives the upload, the replacement and the import of a user archive the same limit, and every other path keeps its own.
- [ ] A second deploy without a change reports none, in either position of the switch.
- [ ] The role README says what the switch opens.

### Upload Accounts

- [ ] An inventory names upload accounts with a user key, a channel and a storage limit.
- [ ] The list of upload accounts is empty by default.
- [ ] The deploy creates each account through the interface of PeerTube with the role User and the password of its `users` entry.
- [ ] The deploy aborts with the name of the key when the `users` entry has no pinned password.
- [ ] The deploy aborts with the name of the key when the `users` entry lists an account of the platform.
- [ ] The deploy refuses to take over an account of somebody else and names it.
- [ ] With and without single sign-on, an upload account signs in with name and password over the interface.
- [ ] Neither Keycloak nor the directory knows an upload account.
- [ ] An upload account uploads into its channel.
- [ ] An upload account gets a 413 beyond its storage limit.
- [ ] An upload account gets a 403 from the administration.
- [ ] A changed password or storage limit reaches the account on the next deploy.
- [ ] A deploy without a change reports none.
- [ ] A deploy without a change does not sign in as an upload account.
- [ ] The sign-in of an account that left the list is refused.
- [ ] The film of an account that left the list still plays.
- [ ] An account that returns to the list signs in again.
- [ ] No password of an upload account appears in the log while `MASK_CREDENTIALS_IN_LOGS` is on.
