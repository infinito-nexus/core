# Administration

## First installation on a server that already runs

The deploy needs no person for the technical part.
It creates the database and its account, the bucket in `web-svc-seaweedfs`, the client `openpost-web` in the existing Keycloak realm, one app each on the deployed Mastodon and Pixelfed, and the break-glass account with the organisation workspace.
It only adds what is missing, so a second deploy leaves all of it as it is, and a deploy that stopped halfway goes on where it stopped.

Deploy OpenPost together with the providers it uses, because the client is written while Keycloak is deployed and the bucket while the object store is.

A person then does these steps once, in this order:

1. Read the message **Name the networks that stay off without their keys** in the deploy log.
   Every network it names is unavailable until its keys are in the inventory; all others work.
2. Sign in at `https://publish.<DOMAIN_PRIMARY>/` with the e-mail address and password of the break-glass account.
   The organisation workspace belongs to this account, so nobody else sees it yet.
3. Invite the people who publish under **Settings → Workspace → Members**, each with a role.
4. Let each invited person sign in with the Keycloak button and accept the invitation.
5. Connect the social accounts in the organisation workspace.
   For the Mastodon, Pixelfed and PeerTube of the same server enter the canonical address with `https://`, not an alias: an alias is unknown to the relay (see [Egress guard and relay](#egress-guard-and-relay)).
6. Plan a post a few minutes ahead, open it on the network once it is out, and delete it there.

Deleting a post in OpenPost removes it from OpenPost only.
What was published stays on the network until somebody deletes it there.

Leave `services.crossposter.routes` empty on the first day; without a route the crossposter does not run at all.

## Accounts and workspaces

OpenPost separates people (accounts) from the places they publish from (workspaces).
Connected social accounts, drafts, schedules and media belong to a workspace, and only its members see them.
Every member holds a workspace role, and only roles with publishing rights may publish or schedule.

The first account of a fresh instance becomes the instance admin, which is why the deploy registers the break-glass account right after the start (see [Break-glass instance admin](#break-glass-instance-admin)).
Instance admins manage users, provider apps and instance settings under **Settings → Instance**; workspace admins invite members and assign their roles under **Settings → Workspace → Members**.

## Single sign-on

The role configures OpenPost's instance-wide OIDC provider against its own confidential Keycloak client `services.sso.oidc.clients.web` (`openpost-web`), rendered by [templates/keycloak/clients.json.j2](./templates/keycloak/clients.json.j2) with the shared client secret, whenever `web-app-keycloak` is deployed.

- Keycloak sends that client's OIDC back-channel logout tokens to `/api/v1/auth/oidc/instance/backchannel-logout`, where `instance` is the id OpenPost gives the provider it builds from `OPENPOST_OIDC_*`.
  OpenPost checks each token's signature, issuer, audience, expiry, event and missing `nonce` itself, answers every other token with HTTP 400 and revokes the OpenPost session whose stored Keycloak `sid` matches the token's.
  A Keycloak logout therefore ends the matching OpenPost session at its next request; without one, an OpenPost session lives 7 days from sign-in.

- Users sign in with the Keycloak button on the login page.
  OpenPost provisions them just in time on their first verified login (`OPENPOST_OIDC_JIT_ENABLED=true`) and matches later logins by its provider `instance` and the subject, so switching the client id keeps every account.
- The `platform_administrator` is listed in `OPENPOST_OIDC_BOOTSTRAP_ALLOWLIST` and becomes instance admin on its first SSO login.
- A just-in-time user starts without access to existing workspaces.
  Grant access by inviting the user from the workspace's team settings; OpenPost does not consume Keycloak groups.
- Password self-registration is closed.
  OpenPost gates password sign-up and just-in-time provisioning with the same switch, so with Keycloak deployed the role keeps `OPENPOST_DISABLE_REGISTRATIONS=false` and the shared proxy answers `POST /api/v1/auth/register` with HTTP 403; without Keycloak the switch itself is set.
- OpenPost ships no LDAP adapter, so the role declares no `ldap` service.
  Directory accounts sign in through Keycloak, which federates OpenLDAP, over OIDC.
- OpenPost never links an SSO identity to an existing account with the same e-mail address automatically.
  The break-glass account therefore uses its own address, and a person who already holds a local account keeps signing in with its password until they delete that account under **Settings → Security** and sign in through Keycloak again.
- For workspaces that require SSO, OpenPost lets the instance admins on its list **SSO break-glass emails** enter with their password plus TOTP or a passkey during an identity-provider outage.
  The role renders no value for `OPENPOST_SSO_BREAK_GLASS_EMAILS`; an instance admin fills the list under **Settings → Configuration → Authentication** and restarts OpenPost.
  Name an instance admin with a local password and a second factor there, not `openpost-breakglass`, which must stay without one.
- Values saved under **Settings → Configuration** win over what the deploy renders, and a later deploy does not reset them.
- OpenPost also offers a trusted-proxy sign-in (`OPENPOST_PROXY_AUTH_SECRET`, header `X-OpenPost-Proxy-User`).
  The role does not enable it; it is the fallback for a deployment that has to front OpenPost with `oauth2-proxy` instead of native OIDC, and it then requires the proxy to strip client-supplied `X-OpenPost-Proxy-*` headers.

## Break-glass instance admin

The deploy bootstraps the local account `openpost-breakglass` (password generated into the inventory) and keeps it an instance admin.
OpenPost makes a registered account an admin only when it is the very first one; when a person signed in through Keycloak before the break-glass account existed, the deploy grants the rights itself.
It never grants them to an account that is linked to a single sign-on identity and stops with that reason instead.
Use the account when Keycloak is unavailable: open `https://publish.<DOMAIN_PRIMARY>/` and sign in with the e-mail address and password from the inventory.
When the inventory password changes, for example through credential rotation, the deploy writes its bcrypt hash into the existing account, so a password changed in the UI is reset on the next deploy as well.
Do not add a second factor to this account: the deploy signs in with the password alone and stops with a message once OpenPost asks for more.
If the deploy reports that the break-glass account can neither sign in nor be registered, the HTTP status in the message names the cause:

- **409** (registration open): another account holds its address or its user name.
  The usual reason is a new e-mail address of the platform administrator, from which the address of the break-glass account is derived: sign in with the old address, change the sign-in e-mail of the account and deploy again.
  An account of another person has to be deleted by that person under **Settings → Security**; OpenPost offers no other account the right to do it.
- **403** (registration closed, as on every server without Keycloak): OpenPost refuses before it looks at names, so first check whether the account still exists under its old address and repair it as for 409.
  If the account is really gone, restore the database from backup, or open the registration under **Settings → Configuration** or with a deploy that includes Keycloak, and close it again afterwards.

## Egress guard and relay

OpenPost protects itself against server-side request forgery with its `netguard` package.
Before it connects to a provider URL that a user entered, such as a Mastodon instance, it resolves the name and refuses the connection when any address lies in a private, loopback, CGNAT, link-local, documentation, benchmarking, multicast or reserved range.
It repeats the check when it dials and on every redirect, ignores proxy variables and offers no switch for built-in providers.

Inside an Infinito.Nexus deployment the sibling vhosts usually resolve to private addresses: the development stack, split-horizon DNS and WireGuard meshes all answer with RFC 1918 or mesh addresses.
The role therefore runs an `nginx` stream relay next to OpenPost:

- The role network uses `192.88.99.0/24`, the deprecated 6to4 relay anycast block (RFC 7526), which `netguard` accepts as a global unicast range and which never leaves the Docker host.
  `meta/networks.yml` declares that block with `outside_pool: true` for that reason, which puts the role in `NETWORK_ROLE_SUBNET_EXCEPTION_ROLES`.
- The relay carries OpenPost's own canonical domain, the canonical domains of the deployed Mastodon, Pixelfed and PeerTube roles, and the public domain of the object store, as network aliases, so OpenPost resolves those names to the relay.
  OpenPost writes media to the object store's public endpoint because browsers upload through the same presigned URLs; the alias keeps those writes on the shared proxy even where that public name only resolves through Tor.
  OpenPost requests its own public media URLs before it lets a provider fetch them. With `svc-net-tor` deployed, the host drops DNS queries from every range outside the internal ones, `192.88.99.0/24` included, so without the alias that check would time out resolving the name.
- The relay reads the SNI of each TLS connection, forwards a mapped name unchanged to the shared OpenResty proxy and closes every other connection.
- Onion services carry no TLS, so the relay also forwards plain HTTP on port 80 to the proxy, which routes it by `Host`; only the aliased names resolve to the relay.
  It forwards to `host.docker.internal`, which points at the Docker host in compose and at the stack host in swarm.
- TLS stays end to end between OpenPost and OpenResty; in self-signed mode OpenPost trusts the platform CA through the compose CA injection.

Every destination that is not one of these aliases still passes through the guard unchanged.
That includes a sibling the server does not run, whose name then resolves like any other name on the internet, and every alias domain of a sibling, which the shared proxy only redirects.
The role network carries IPv4 only, because the guard refuses a name as soon as one of its addresses is private, and an IPv6 address of a Docker network always is.
The relay keeps no state: while the shared proxy restarts, a connection fails at the latest after `services.relay.timeouts.connect`, and the next one goes through once the proxy listens again.
A sibling instance that runs on another host is covered as long as the shared proxy of this host serves its vhost; a Fediverse instance outside the deployment needs no relay because it resolves to public addresses.
OpenPost's Mastodon registration accepts `https` on port 443 only, so the relay requires TLS on the sibling vhosts.

## Provider credentials

Developer app credentials live in the central `API` mapping of `group_vars/all/18_api.yml` and are overridden in the vault-encrypted inventory.
A network whose entry is incomplete (`lookup('api_enabled', '<provider>')` is false) is not configured in OpenPost and cannot be connected; the deploy names every such network and goes on with the others.

| `API` entry | OpenPost setting | Networks |
|---|---|---|
| `x` | `X_CLIENT_ID`, `X_CLIENT_SECRET` | X |
| `meta` | `OPENPOST_PROVIDER_APPS` entries `facebook` and `instagram` | Facebook Pages, Instagram |
| `threads` | `THREADS_CLIENT_ID`, `THREADS_CLIENT_SECRET` | Threads |
| `linkedin` | `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET` | LinkedIn |
| `youtube` | `OPENPOST_PROVIDER_APPS` entry `youtube` | YouTube |
| `tiktok` | `OPENPOST_PROVIDER_APPS` entry `tiktok` | TikTok |

Mastodon, Pixelfed, PeerTube and Bluesky need no operator credentials: PeerTube exchanges the user's password once for tokens, and Bluesky uses an app password.
For Mastodon and Pixelfed the deploy registers an `OpenPost` app on every deployed sibling instance once, stores its credentials in `fediverse-apps.json` in the role's config directory and renders them into `MASTODON_SERVERS` and `PIXELFED_SERVERS`, named by the instance's canonical URL with a trailing slash.
When an administrator of the sibling deletes that app, remove its entry from `fediverse-apps.json` and deploy again; the deploy then registers a new one.
OpenPost registers an app on any other Mastodon or Pixelfed by itself.
Enter such an instance with its scheme, `https://mastodon.example`: with the bare host name the code exchange does not find the app OpenPost just registered and refuses with `provider operation is not ready: needs_configuration`.
The pinned entries carry a name that differs from their URL, because OpenPost hides a server named exactly like its URL from the connect dialog, which then falls back to its own registration and accepts only `https://` instances.
Its code exchange strips the trailing slash, so readiness still matches the canonical URL, and onion instances served over plain HTTP connect through the pinned app.
Pixelfed registers API apps without an owner, and Laravel Passport 13 then treats them as `client_credentials` clients and rejects every token whose user ID equals the app's client ID, which on a fresh instance is the administrator and app number 1.
The deploy therefore makes the Pixelfed administrator the owner of OpenPost's Pixelfed app on every run.
Every callback URL has the form `https://publish.<DOMAIN_PRIMARY>/api/v1/accounts/<provider>/callback`.

## Provider simulator

Variant 0 of `meta/variants.yml` starts a WireMock `simulator` on the role network that answers for X, Facebook, Instagram, YouTube and TikTok under their real API host names, and as a Mastodon nobody pinned under `mastodon.invalid`.
Next to it runs the fake `provider`, a small stateful Python service built from `files/provider/Dockerfile` and the `files/python/provider/` package that plays LinkedIn on `www.linkedin.com` and `api.linkedin.com`: members sign up on `/signup`, grant OpenPost access on the consent page, and the fake keeps the tokens, images and posts it receives.
The deploy signs a certificate for all those names with a per-deploy test CA in the role's config directory, OpenPost trusts that CA through `SSL_CERT_DIR`, and the role renders `simulator-<provider>` credentials instead of the `API` entries for the simulated providers.
The keystore that carries the certificate uses WireMock's built-in keystore password, so WireMock starts without any password on its command line.
The variants that run the fake also declare its `provider` domain and vhost, so the shared proxy serves it on `provider.publish.<DOMAIN_PRIMARY>` in compose and swarm alike; Playwright routes `https://www.linkedin.com/` there, the CLI probe signs its member up there, and `/__fake/linkedin/posts` lists what OpenPost delivered.
The mappings live in `files/simulator/openpost.json`; a post whose text contains `[simulate-429]` or `[simulate-503]` gets that answer from the X endpoint once, one with `[simulate-503-always]` or `[simulate-400]` every time.
OpenPost retries a 429 by itself after the reset header, but treats a 503 to a write as an ambiguous delivery: the destination stays in "Manual review required", its retry is refused, and after confirming on the network that nothing was posted the post has to be published again to that destination.
A destination that failed with a definite rejection can be retried on its own.
TikTok renditions need `content_posting_method`, `privacy_level` and `music_usage_confirmed`, YouTube renditions need `privacy` and `category_id` and wait for the media analysis to finish, and LinkedIn Organization Pages stay off, so a LinkedIn account connects as the member's personal profile.
The simulator and the fake provider never run in production; leave the variant to CI and local tests.

## Networks

| Network | Post types | Developer app and account | Scopes | Review or verification | Quota | Cost (October 2026) | Token upkeep |
|---|---|---|---|---|---|---|---|
| Mastodon | Text, up to 4 images or one video, threads, scheduling | None; any instance, account of the user | `read write` | None | Set by the instance | None | Tokens do not expire |
| Pixelfed | Up to 4 photos, albums | None; any instance | `read write` | None | Set by the instance | None | Tokens do not expire |
| PeerTube | One video per post to one channel | None; instance username and password | Password exchanged once | None | Instance upload quota | None | OAuth tokens stored encrypted; the password is never stored |
| Bluesky | Text, up to 4 images or one MP4, threads | None; app password | App password | None | About 1,666 creates per hour | None | Sessions last up to 180 days and renew from the app password |
| Facebook Pages | Text, 1–10 images, public video URL, Stories, Reels | Meta Business app; Facebook Page | `pages_manage_posts`, `pages_read_engagement`, `pages_show_list`, `business_management` and the further scopes in the upstream `.env.example` | Standard Access for app-role users without App Review; App Review for everyone else | Reels: 30 per Page per 24 h | No fee found | Long-lived Page tokens do not expire |
| Instagram | Images, carousels, Reels, Stories; no text-only posts | Meta app; Business or Creator account | `instagram_basic`, `instagram_content_publish`, `pages_show_list` and further scopes | App Review for non-role users | 100 per 24 h | No fee found | Instagram Login tokens last 60 days and refresh |
| X | Text (280 weighted characters), up to 4 images or one video, threads | X developer app with prepaid credits | `tweet.read`, `tweet.write`, `users.read`, `offline.access` | None beyond the developer agreement | 100 per 15 min per user | $0.015 per post, $0.20 per post with a URL | Access tokens refresh via `offline.access` |
| YouTube | One video or Short per post, no text or image posts | Google OAuth client; YouTube channel | `youtube.upload`, `youtube.readonly`, `userinfo.profile`, `userinfo.email` | Production status and Google verification for sensitive scopes | 100 `videos.insert` calls per day | No fee found | Testing-status refresh tokens expire after 7 days |
| LinkedIn | Text, images, documents, one MP4 | LinkedIn app; member or Organization Page | `openid`, `profile`, `w_member_social`; organization scopes need approval | Community Management API vetting of the legal entity | Development tier: 500 calls per app per day | No fee found | 60-day tokens without refresh |
| Threads | Text (500 characters), image or carousel, video | Meta app with the Threads product | `threads_basic`, `threads_content_publish` | App Review for non-role users | 250 per 24 h | No fee found | 60 days, refreshable |
| TikTok | One video or 1–35 photos; no text-only posts | TikTok developer app | `user.info.basic`, `video.publish`, `video.upload` | Content Posting API audit | About 15 per creator per day | No fee found | Not researched |

Sources: the [OpenPost provider reference](https://github.com/getopenpost/openpost/blob/0deadaf7bbf3b3be045e783c3eeef323c9e3c440/docs/reference/providers/index.md), its [environment variables](https://github.com/getopenpost/openpost/blob/0deadaf7bbf3b3be045e783c3eeef323c9e3c440/docs/reference/configuration/environment-variables.md) and the platform sources listed in the role's requirement.

## Crossposter

The crossposter polls Mastodon, Pixelfed and PeerTube accounts and hands every new post to OpenPost through a workspace API token that the deploy issues for the organisation workspace.
It runs in [Node-RED](../web-app-nodered/README.md) as one sync per platform: `mastodon-openpost`, `pixelfed-openpost` and `peertube-openpost`.
A sync is active while at least one route reads its platform.
With `services.crossposter.enabled: false` none is active, and the routes and the posts that still wait stay for later.
Its page of runs, its lock, its retries and its health check are described in [Sync.md](../web-app-nodered/Sync.md).
The rules lie in this role and not in the role of a source, because all three sources share them and every route, token and publication belongs to OpenPost.

The crossposter keeps its cursors and delivery records in the `crossposter` schema of the OpenPost database.
The deploy gives it a database account of its own, which reaches this schema and no other table of OpenPost.

The deploy stops before it changes anything when the routes cannot run, and names the way out:

- [web-app-nodered](../web-app-nodered/README.md) is not deployed together with OpenPost.
- OpenPost or Node-RED uses a dedicated database server, so that Node-RED cannot reach the queue.
- The application of a route's `source.platform` is not deployed on this server.

### Routes

Routes live under `services.crossposter.routes` of `web-app-openpost` in the inventory:

```yaml
applications:
  web-app-openpost:
    services:
      crossposter:
        poll_interval_seconds: 60
        opt_out_tag: nocrosspost
        retry:
          max_attempts: 8
          base_seconds: 30
          cap_seconds: 3600
        notify:
          recipients:
            - press@example.org
        routes:
          - name: press-mastodon
            source:
              platform: mastodon
              base_url: "https://microblog.example.org"
              account: press
              token: "{{ vault_crosspost_press_mastodon_token }}"
            filters:
              visibility: [public]
              exclude_replies: true
              exclude_reblogs: true
              tags: []
              media: any
            targets:
              social_set: Commercial
            mode: review
            attribution:
              default: "{text}\n\n{source_url}"
              x: "{text}"
```

| Key | Meaning |
|---|---|
| `source.platform` | `mastodon`, `pixelfed` or `peertube`. |
| `source.account` | Mastodon or Pixelfed username, or PeerTube channel name. |
| `source.token` | Read token of the source account, vault-encrypted; leave it empty for PeerTube. Node-RED keeps it encrypted; it is never an environment variable. |
| `filters.visibility` | Visibilities that are forwarded, usually `[public]`. |
| `filters.tags` | Forward only posts carrying one of these hashtags; empty forwards every post. |
| `filters.media` | `any`, `required` or `none`. |
| `targets` | Either `social_set` (name of an OpenPost Social Set) or `accounts` (list of account slugs). |
| `mode` | `review` creates an unscheduled draft; `auto` publishes immediately. New routes start in `review`. |
| `attribution` | Template per network with `{text}` and `{source_url}`; `default` covers networks without their own entry. |

A route is left out of the deployed configuration while the OpenPost service of its `source.platform` (`services.mastodon`, `services.pixelfed` or `services.peertube`) is disabled, for example PeerTube on an onion-only deployment, since PeerTube refuses the onion.
The deploy validates every remaining route against OpenPost and fails with the route name and the field when a platform is unknown, a token is missing or a target is not connected.
A PeerTube route needs no token, because PeerTube lists public videos to everybody.
Connect the target accounts and create the Social Set in OpenPost before adding the route.
The members of an existing Social Set never stop a deploy, because editors change them in the desk.
When a target is disconnected later, only its route is affected: the other targets of the route go on, and a route without any target pauses.
The page of runs names a paused route and a lost account of `targets.accounts`, and a mail follows after the last try; an account that left a Social Set is not named, because OpenPost no longer lists it.

A paused route keeps its place.
**Once a target is back, it forwards everything that was posted in the meantime, and in `auto` mode it publishes it.**
To leave those posts out, give the route a new `name` and deploy before you connect the target again: a new name is a new activation.
Posts that were already queued are retried up to `retry.max_attempts` and then reported as failed when their account of `targets.accounts` is not connected, or when the whole Social Set is empty; the other targets get theirs.
A queued post for an account that left the Social Set is reported as failed at once.

A Social Set may hold networks the crossposter has no text rules for, such as Discord; it skips them and names them on the page of runs.
On the CI rounds with the provider simulator the routes carry no token: the deploy mints read tokens on the local instances, connects the local Mastodon account and creates the empty Social Sets that the tests fill; the tests then wait two polls until the routes are active.

### Review and auto

In `review` mode an editor finds the crossposted post among the drafts of the desk, adjusts it and schedules or publishes it.
In `auto` mode the crossposter publishes immediately.
A post with a content warning, or with mentions that a commercial network cannot resolve, always becomes a draft.

Activating a route forwards none of the account's existing posts: its cursor starts at the newest post, and it starts only once every account of `targets.accounts`, or one member of the Social Set, is connected.
Changing the platform, the address or the account of a route counts as a new activation, so the posts of the new account stay where they are.
So does the first start after an update from a role version that did not store the source of a route.
A post found under `review` is delivered with the mode the route has at delivery time.
Before you switch a route to `auto`, list the items (see [Failed deliveries](#failed-deliveries)) and wait until none is `pending`.
Each poll costs a route one request plus one per further page of new posts (on Mastodon at most five), and on PeerTube one more per new video (20 per poll, the oldest first, the rest follows with the next polls; videos published in the same moment go together, even when they are more), so the default 60-second interval stays far below Mastodon's and Pixelfed's 300 requests per five minutes and PeerTube's API limit.
An author keeps a single post local by adding the `#nocrosspost` hashtag.
This also works while the post waits: a delivery reads the post again, sends it as it is now, and applies the filters of the route once more.
Posts that OpenPost itself published to Mastodon are never forwarded again, so one Mastodon account can be source and target.
Pixelfed and PeerTube do not tell which application published a post.
Never use a Pixelfed or PeerTube account as source and target at once: in `auto` mode its posts would travel in circles.

### Attribution and X cost

Each network gets its own template.
The default X template omits the source link, because a post with a URL costs about 13 times more on the X API.
Text is shortened to each network's limit without breaking words, links or hashtags, and Fediverse mentions become plain names on X and profile links elsewhere.

### Source tokens

| Platform | How to create the read token |
|---|---|
| Mastodon | Preferences → Development → New application with the `read` scope, then copy the access token. |
| Pixelfed | Settings → Applications → Personal access tokens, create one with the `read` scope. If the page offers no token, an administrator first creates a personal access client on the Pixelfed server with `php artisan passport:client --personal`. |
| PeerTube | None needed: PeerTube lists the public videos of a channel to everybody, and its tokens end after a day. |

### Failed deliveries

Transient errors (network errors, HTTP 429 and 5xx) are retried with capped exponential backoff and jitter that honours `Retry-After` and rate-limit reset headers.
When OpenPost reports a provider outage for an automatic publication, the crossposter publishes it again under a new idempotency key.
While a source is down or refuses the token of its route, the route pauses and its queued posts wait without losing a try.
After `retry.max_attempts` the item is dead-lettered; a permanent rejection by the provider marks it failed.
Both reach the operator of Node-RED and `notify.recipients` in one mail per run, with the source post, the target and the last error.
Without a mail service they stay on the page of runs.

A post that is queued in one run is handed to OpenPost in the next, so it arrives within two intervals.
The page of runs shows what waits, with its last error and the time of the next try.
A post stays out of it once it is delivered; list every crossposted item with its state in the database:

```bash
container exec postgres psql -U postgres -d openpost -c \
  "SELECT id, state, route, network, target, attempts, source_url, publication_id, last_error FROM crossposter.items ORDER BY id"
```

When you take a route out, its posts that still wait end as `dead_lettered` with the reason `the route was removed`.
When you take out the last route, no sync runs any more, and they end with the first run of another route.

A dead-lettered item stays in that state; publish the post again from the OpenPost desk when the cause is fixed.
An item whose draft somebody deleted in OpenPost ends as `discarded` and is not asked for again.
So does an item whose post its route leaves out by the time of the delivery; a draft that OpenPost holds by then stays a draft.
A new try goes on with the publication an earlier one left: in `auto` mode it brings a draft to the present text of the post, in `review` mode the draft stays as the editors have it.

## Unsupported features and workarounds

| Limitation | Workaround |
|---|---|
| TikTok's content sharing guidelines reject in-house upload tools as a use case for the Content Posting API. | Publish to TikTok manually, or apply with a use case TikTok accepts; keep TikTok credentials empty until then. |
| X charges $0.20 instead of $0.015 for a post that contains a URL. | Write the X rendition without links, or accept the surcharge per post. |
| X forbids identical content across accounts of the same owner. | Give each X account its own rendition. |
| On an onion-only deployment OpenPost marks uploaded media as unreachable for providers, because X, Meta, LinkedIn, YouTube and TikTok cannot fetch from a `.onion` origin. | Serve media from object storage with a clearnet public URL, or publish text-only posts to commercial networks. |
| OpenPost cannot connect a Mastodon or Pixelfed instance served only on a `.onion` name: its Go resolver refuses to look up `.onion` names (RFC 7686), and its own app registration accepts only `https://` instances. The deploy therefore pins no app for an onion sibling, and the CI connect checks skip it. | Connect the instance through a clearnet name. The crossposter still reads onion sources of this server, because the deploy names them to Node-RED. |
| On a compose deployment served on `.onion`, single sign-on fails: OpenPost reaches the onion Keycloak only through Tor's SOCKS port, which `svc-net-tor` opens to the internal ranges, and OpenPost's role subnet `192.88.99.0/24` is not one of them. The CI round with SSO therefore runs clearnet only. | Sign in with a native OpenPost account on onion deployments. |
| OpenPost's X budget guardrail (`OPENPOST_X_MONTHLY_BUDGET_MICROUSD`) applies only in its cloud edition. | Cap X spending through the prepaid credits of the X developer account. |
| Instagram accepts JPEG only and fetches media from a public URL. | Deploy `web-svc-seaweedfs` so media gets public HTTPS URLs; convert other image formats before upload. |
| Facebook, Instagram, Threads and TikTok fetch media from public HTTPS URLs. | Same as above; without `web-svc-seaweedfs` media is served under `/media/` of the public OpenPost domain, which also works when that domain is reachable from the internet. |
| LinkedIn requires vetting of the legal entity and re-authorisation every 60 days. | Plan the vetting before launch and schedule a re-authorisation reminder. |
| YouTube projects in testing status lose refresh tokens after 7 days. | Move the Google OAuth client to production status and complete verification. |
| Bluesky is also reachable without OpenPost through `web-app-bridgy-fed`. | Use the bridge for automatic federation and OpenPost for deliberate Bluesky-native posts. |
| OpenPost connects PeerTube only through the OAuth password grant, and PeerTube accounts that sign in through Keycloak have no local password. | Connect a local PeerTube account: the `root` account, which a fresh `web-app-peertube` instance creates with the first 50 characters of the platform administrator's password, or one the PeerTube administrator creates for publishing. PeerTube then asks for the channel each video goes to. |
| Sibling Fediverse instances are reachable only over TLS on port 443. | Keep TLS enabled for `web-app-mastodon`, `web-app-pixelfed` and `web-app-peertube`. |
| OpenPost's media upload, avatar upload and instance backup routes believe `X-Forwarded-Proto` only from loopback, link-local or private peers, unlike the rest of its API, which follows `OPENPOST_TRUSTED_PROXY_CIDRS`. Behind the shared proxy on the role subnet `192.88.99.0/24` they take an HTTPS session for plain HTTP and refuse it as cross-site (HTTP 403 `cross-site session request rejected`) whenever media stays in the role volume. | The role adds one location for exactly those routes to its vhost (`templates/nginx/echo_routes.conf.j2`). It forwards them as plain HTTP and rewrites the browser's own `https://` origin to `http://`, so both sides agree in compose and swarm; OpenPost still compares the origin's host. |

## Data processing and dependencies

- Every network receives exactly what a user publishes to it: the rendition text, attached media, alt text and post settings, plus the OAuth tokens of the connected account.
- Facebook, Instagram, Threads and TikTok additionally download the attached media from its public URL.
- Provider tokens and provider-app secrets are stored in Postgres encrypted with AES-256-GCM under `OPENPOST_ENCRYPTION_KEY`; the key lives in the inventory and is needed to restore a backup.
- Diagnostics, the update check, PostHog telemetry, the feedback form, public profiles, stock media search and workflow AI are disabled, so the instance sends nothing to OpenPost's maintainers or to AI providers.
- Third-party dependencies at runtime are the APIs of the connected networks only.
- OpenPost is licensed AGPL-3.0-only.
  The role deploys the unmodified upstream image and links its source, which satisfies the AGPL's source-offer obligation for network users; the role's own files remain under the Business Source License 1.1.

## Backup, restore and upgrades

- With `web-svc-seaweedfs` deployed, browsers upload media directly to its public S3 vhost through presigned URLs, which is why `OPENPOST_S3_ENDPOINT` is the public endpoint and the CSP allows it in `connect-src`; OpenPost deduplicates identical files by content hash.
  With `TLS_MODE=self_signed` the role always mounts the root CA into OpenPost and adds it to `SSL_CERT_DIR`, because an onion-primary OpenPost receives no CA injection while that vhost and the local Fediverse siblings behind the relay stay on clearnet HTTPS.
- The platform backup covers the OpenPost database in the shared Postgres and the `openpost_media` volume; media in `web-svc-seaweedfs` is covered by that role's backup.
- A restore needs the database, the media and the inventory secrets, especially `encryption_key`; without it the stored provider tokens cannot be decrypted and every network has to be reconnected. The key is pinned `rotatable: false` because OpenPost refuses to start once a stored row no longer decrypts; the other secrets rotate freely.
- Changing the pinned version in `meta/services.yml` and redeploying runs OpenPost's own migrations, which take a Postgres advisory lock.
  Only the latest upstream release receives security fixes, so follow new release tags promptly.

## Staging checklist

Run these checks against real platforms after onboarding a network and after every OpenPost upgrade:

1. Connect the account in a staging workspace and confirm OpenPost shows it as connected.
2. Publish a text post (where supported), an image post and a video post immediately.
3. Schedule a post five minutes ahead and confirm it appears on time.
4. Open each published post through the link in OpenPost.
5. Disconnect the account and reconnect it to confirm token renewal.
6. Record the result in the matrix below.

## Verified combinations

Each row names the version it was recorded with; the role pins a later one, so repeat a check before you rely on it.

| Network | Content type | OpenPost version | Date | Result |
|---|---|---|---|---|
| Mastodon (local instance) | Text | v7.22.9 | 2026-10-22 | Published, CI end-to-end test |
| Pixelfed (local instance) | Image | v7.22.9 | 2026-10-22 | Published, CI end-to-end test |
| PeerTube (local instance) | Video | v7.22.9 | 2026-10-22 | Published to the `root` channel, CI end-to-end test |
| X (simulator) | Text, scheduled text | v7.22.9 | 2026-10-22 | Published; 429 retried, 503 held for manual review, 400 failed |
| Facebook Pages (simulator) | Text to two Pages | v7.22.9 | 2026-10-22 | Published |
| Instagram (simulator) | JPEG image | v7.22.9 | 2026-10-22 | Published from a public media URL |
| YouTube (simulator) | Video | v7.22.9 | 2026-10-22 | Published through a resumable upload |
| LinkedIn (fake provider) | Text, crossposted from Mastodon and edited in the desk | v7.22.9 | not yet verified | CI end-to-end test |
| TikTok (simulator) | Photo | v7.22.9 | 2026-10-22 | Published |
| Facebook Pages | Text, image | v7.22.9 | not yet verified | Manual staging check |
| Instagram | Image | v7.22.9 | not yet verified | Manual staging check |
| X | Text | v7.22.9 | not yet verified | Manual staging check |
| YouTube | Video | v7.22.9 | not yet verified | Manual staging check |
