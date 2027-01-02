# Polis

## Description

[Polis](https://compdemocracy.org/polis/) asks many people for their opinion at once. People submit short statements and vote agree, disagree or pass on the statements of others. From the votes Polis works out which groups think alike, where they agree and where they differ.

## Overview

This role builds Polis from the pinned upstream release (`ref` and `ref_commit` in [meta/services.yml](./meta/services.yml)), because upstream publishes no current image. It runs four containers:

- **polis:** The Node server with the pages and the API. It applies the database migrations before it answers.
- **file-server:** The built pages for participants, administrators and reports.
- **math:** The Python worker that turns the votes into groups and counts.
- **database:** A PostgreSQL 17 that only this role uses, because the pinned release does not run on the shared database.

An administrator opens `https://polis.<your-domain>`, signs in, creates a conversation, adds the first statements and passes on the link `https://polis.<your-domain>/<conversation-id>`. The Monitor page counts votes, and the Reports page creates a link to the result.

### Who takes part

One setting in the inventory counts for the whole installation:

```yaml
applications:
  web-app-polis:
    services:
      polis:
        participation: verified
```

| Value | Who votes and submits statements |
|---|---|
| `guest` (default) | Everybody who has the link of a conversation. The browser keeps a signed token, so a returning person is recognised. A second browser or a private window counts as another person. |
| `verified` | Only accounts in one of the two groups below. The server answers a vote or a statement without a sign-in with HTTP 401, and the page leads to the sign-in and back to the conversation. A statement waits in its box, a vote is clicked again. |

Reading a conversation and its report needs no account in either mode. Any other value stops the deploy.

[`infinito administration inventory credentials reset`](../../docs/administration/deploy.md) renews the key that signs the tokens, so the server no longer recognises the guests who took part before. Reset the credentials of this role only after a leak or between two conversations.

Choose the value before the first conversation. After a change to `verified` the votes of guests stay, and the same people can vote again with an account. Nothing on the page says in advance that an account is needed, so write it into the description of the conversation.

### Who administers

The access token carries the groups of the account. [Administration RBAC](../../docs/administration/configuration/rbac.md) shows how an account gets into a group.

| Group | Rights |
|---|---|
| `roles/web-app-polis/administrator` | Signs in, creates conversations, and moderates, reports and closes every conversation |
| `roles/web-app-polis/user` | Signs in and takes part |
| Neither | The server refuses the account with HTTP 403. Where a guest may read or vote, the account counts as a guest |

Polis shows the button for a new conversation to every account, and the server refuses everybody but administrators. An administrator's list shows the conversations of every administrator, the newest 999 at most. An older one opens at `https://polis.<your-domain>/m/<conversation-id>`.

Before a new conversation Polis advertises a paid plan of the upstream project. The button "Create Conversation" in that window goes on without it.

### Changes to the source

The build applies the patches in `files/patch/` and stops when one of them no longer fits the pinned source:

| Patch | What it does |
|---|---|
| `access.patch` | Lets the groups decide who signs in and who administers, enforces `participation`, tells a refused account why, and removes what this role does not offer: conversations created by a site id, invitations by e-mail, invite trees, and two account routes that no page uses |
| `foreign-hosts.patch` | Takes the visit counter, the donation form and the example topic map out of the pages, so that the browser asks no foreign host |
| `inline-script.patch` | Moves the inline event handler of the help icon into the script, so that the content security policy can block inline handlers and the icon answers the keyboard, and escapes the text of a conversation in the start data of the page |
| `mail.patch` | Sends mail over SMTP instead of Amazon SES and signs the links in it with a key of the installation |
| `public-address.patch` | Writes links with the address of the installation instead of `pol.is`. A page uses the address the visitor used, so that the domain and the onion address both work. Mails and feeds use the domain |
| `sign-in.patch` | Makes the voting page recognise a signed-in account, leads a guest to the sign-in where one is needed, keeps a statement until the server has stored it, and drops the link from the sign-in page to itself |
| `source-offer.patch` | Links the source of the running version on every page, adds the notice of the change, and takes out the terms and the privacy text of the upstream project, which speak for `pol.is` |

Polis is under the AGPL-3.0, which grants the users of a changed version its source. The build packs the patched source together with the Dockerfile and the patches, and `https://polis.<your-domain>/source.tar.gz` offers it. The patches change files under that licence.

## Features

- **Guests or verified accounts:** One setting decides who votes, and the server enforces it.
- **Platform groups:** The groups of the platform decide who signs in and who administers.
- **Login methods:** SSO only. The pages are a public OIDC client with PKCE and have no password form, so [meta/services.yml](./meta/services.yml) marks the `sso` key `nocheck: login-methods` instead of declaring a `login.method` block.
- **Accounts by subject:** Polis links an account to the OIDC `sub` claim, so a changed user name or e-mail address keeps the conversations and votes. It reads the name and the e-mail address at the first sign-in only and has no profile page.
- **Mail through the platform:** Polis sends over the mail server of the platform. Without one it sends no mail.
- **No outside services:** Translation, language models, cloud storage, visit counters and tracing are off or taken out.
- **Backup:** The database is dumped with the volume backup when `svc-bkp-volume-2-local` runs on the host.

## Developer Notes

- **Break-glass path:** Polis has no local administrator. When Keycloak is not available, nobody signs in, and the data is reached through the database container alone.
- **Removed members:** A token stays valid until it ends. An account that leaves a group keeps its rights for at most `services.polis.token_lifespan_seconds`.
- **Own database:** The shared database is PostgreSQL 19. The migrations of the pinned release stop there with `queue catalog drift: polis_queue_jobs`.
- **Database password:** PostgreSQL reads `POSTGRES_PASSWORD` only when it creates the volume. The container of this role therefore starts with [database.sh](./files/shell/database.sh), which writes the current `database_password` into an existing database before it accepts a connection. A changed password works after the next deploy, in compose and in swarm mode.
- **Database roles:** The migrations create roles that own parts of the database. The backup therefore dumps the whole instance instead of the single database, and a restore brings the roles back with it.
- **Privacy notice:** The pages of Polis link none. The platform bar shows the legal links of the instance on every page while `web-svc-menu` and `web-svc-legal` are deployed. Without them, an operator adds the notice to the description of each conversation.
- **Two switches of a conversation:** A new statement appears at once unless "No comments shown without moderator approval" is on. "Prompt participants to subscribe to updates" asks for an e-mail address and is on at first. Turn it off when the platform has no mail server.
- **Closing instead of deleting:** Polis closes a conversation and cannot delete one.
- **Personal data:** Polis deletes nothing by itself and has no page for it. The name and the e-mail address of an account are in the columns `hname` and `email` of `users`, the address for updates of a conversation is in `subscribe_email` of `participants_extended`. The table `oidc_user_mappings` links the account to its Keycloak account. A request for erasure is answered in the database container: set these columns to `NULL` and delete the row of the account in `oidc_user_mappings`. The votes and statements then belong to a number that leads to nobody, and a later sign-in starts a new account. Read the statements for names as well. Older backups keep the data until they expire.
- **Topic maps:** The report asks for topics by language models at `/api/v3/delphi`. This role does not run that part, so the request ends with an error in the server log and the report shows the result without topics.
- **New release:** Change `ref` together with `ref_commit`. The base images in [meta/services.yml](./meta/services.yml) follow the Dockerfiles, `queue-rs/rust-toolchain.toml` and `delphi/requirements.lock` of that release. The PostgreSQL version follows the check in the migrations.

## Further Resources

- [Upstream repository](https://github.com/compdemocracy/polis)
- [Knowledge base of the Computational Democracy Project](https://compdemocracy.org/)
- [Licence: AGPL-3.0](https://github.com/compdemocracy/polis/blob/v2.55.1/LICENSE)
