# Bluesky login-broker

OIDC to Bluesky-PDS app-password broker (variant A+ per requirement
013, web-app-bluesky per-role notes).

The broker sits behind `web-app-keycloak`'s SSO-proxy sidecar and in front of the
official `@bluesky-social/social-app` web client. On a user's first
OIDC-authenticated visit, the broker:

1. Derives the handle `<username>.<PDS_HANDLE_DOMAIN>` from the
   Keycloak username, or `i8-<username>.<PDS_HANDLE_DOMAIN>` when the
   PDS answers `Reserved handle`. A first label longer than 18
   characters cannot be a handle; the broker then shows a form at
   `/sso/handle` where the user picks one of 3 to 18 characters from
   `[a-z0-9-]` that contains a hyphen and never contains `i8-`.
2. Provisions a Bluesky PDS account via
   `com.atproto.server.createAccount` if `BROKER_STORE_PATH` holds no
   entry for the username yet. Before it asks the PDS, it encrypts the
   synthesised app-password with **AES-256-GCM** and records the handle
   and the ciphertext there, keyed by the Keycloak username; it adds
   the DID once the PDS has answered.
3. Decrypts the stored app-password in-process and exchanges it for
   a PDS session via `com.atproto.server.createSession`.
4. Renders an HTML handoff page that drops the resulting session
   JWTs into `localStorage["BSKY_STORAGE"]` (the canonical
   `social-app` storage key), sets a short-lived
   `bsky_handoff_done=1` cookie, and redirects to `/`.

For subsequent requests carrying that cookie, the broker reverse-
proxies to the `social-app` upstream so the user appears to log in
to Bluesky purely via Keycloak SSO without ever seeing the
synthesised app-password.

## Required environment

| Variable                          | Purpose                                                                   |
|-----------------------------------|---------------------------------------------------------------------------|
| `BROKER_PORT`                     | TCP port to listen on (default `8080`).                                   |
| `SOCIAL_APP_URL`                  | Reverse-proxy upstream (`http://web:8100`).                               |
| `PDS_URL`                         | Public Bluesky PDS base URL (`https://api.bluesky.<domain>`), written into the browser `service` field. |
| `PDS_INTERNAL_URL`                | In-stack PDS URL for server-side XRPC calls (`http://pds:3000`); defaults to `PDS_URL` when unset.       |
| `PDS_HANDLE_DOMAIN`               | Suffix for synthesised handles (`<DOMAIN_PRIMARY>`).                      |
| `BROKER_STORE_PATH`               | JSON file in the broker volume that maps usernames to their PDS account.  |
| `PDS_ADMIN_PASSWORD`              | PDS admin password: mints a one-use invite before every `createAccount` and resets lost passwords. |
| `KC_ADMIN_BASE_URL`               | Keycloak base URL (`https://auth.<domain>`).                              |
| `KC_ADMIN_REALM`                  | Realm of the broker's service account (typically the same as user realm).|
| `KC_ADMIN_CLIENT_ID`              | Service-account client ID.                                                |
| `KC_ADMIN_CLIENT_SECRET`          | Service-account client secret.                                            |
| `KC_USER_REALM`                   | Realm where end-user accounts live (typically same as admin realm).       |
| `BLUESKY_BRIDGE_ENCRYPTION_KEY`   | base64-encoded 32 random bytes; AES-256-GCM key.                          |
| `HANDOFF_COOKIE_NAME`             | Override the cookie name (default `bsky_handoff_done`).                   |
| `HANDOFF_COOKIE_MAX_AGE`          | Cookie lifetime in seconds (default `3300`, roughly 55 minutes).          |
| `INSECURE_TLS`                    | If `true`, skip TLS verification on outbound calls (for local CA).        |
| `OIDC_NAME_CLAIM`                 | Access token claim the broker writes as `displayName` of the `app.bsky.actor.profile` record. |

## Handle form

`GET` on any path for a user without a usable derived handle renders the
form. It prefills the first label `suggestLabel` (`handle.js`) builds from
the username, then from the local part of the e-mail address, with middle
words cut to their initial (`kevin.veen.birkenbach` becomes
`kevin-v-birkenbach`), and previews the full handle
`@<label>.<PDS_HANDLE_DOMAIN>` while the user types. The input carries
`minlength`, `maxlength` and `CHOSEN_LABEL_PATTERN`, which accept exactly
what `chosenLabelError` accepts. The page takes its colours, font and dark
mode from the `--design-*` variables the front proxy injects.

Every rendering carries a hidden `token`: the issue time and an HMAC-SHA256
over the Keycloak username and that time, keyed from
`BLUESKY_BRIDGE_ENCRYPTION_KEY`, valid for one hour. `POST /sso/handle`
answers:

- **403 text** when `Origin` names a host other than `X-Forwarded-Host`
  (or `Host`). `Origin: null` and a missing `Origin` pass this step.
- **403 form** with a fresh token when the token is missing, belongs to
  another username, does not verify or has expired.
- **400 form** when `chosenLabelError` rejects the label, **409 form** when
  the PDS reports the handle as taken.

The page sets the referrer policy `same-origin` through its `meta` tag; the
browser then sends the page's own origin as `Origin` with the `POST`.

User-facing texts live in `messages.js`, keyed, with `{placeholder}` tokens.

## Handle held by another account

When the handle that belongs to a username is taken on the PDS, the broker
adopts the account only if the admin password opens it, as it does for an
account the deploy made. Every other holder keeps the account, and the person
gets a **409 text**. An administrator then renames the holder's account, or,
when it is the person's own older account, sets its password to the PDS admin
password; the next sign-in adopts it.

The broker never adopts an account under a handle the person chose in the
form. When the broker store is lost, restore it from the backup: without it
the form answers such a person with the **409 form** for their own handle.

## Forwarded identity

The upstream `oauth2-proxy` MUST set `X-Forwarded-Preferred-Username`
and `X-Forwarded-Email` on every request that reaches the broker. The
broker keys every account on `X-Forwarded-Preferred-Username` alone and
never reads `X-Forwarded-User`, which carries the e-mail address.
Without `X-Forwarded-Preferred-Username`, the broker returns HTTP 401,
there is no anonymous fallback by design.

On every handoff the broker reads `OIDC_NAME_CLAIM` from `X-Forwarded-Access-Token` and writes it as `displayName` into the user's `app.bsky.actor.profile` record, keeping the other fields of the record. The broker removes `X-Forwarded-Access-Token` from every request it proxies to social-app.

## Failure modes

- **PDS unreachable:** the broker bubbles up the createAccount or
  createSession failure and the user sees an HTML error page on the
  handoff route. Re-trying the visit after PDS recovery completes
  the handoff.
- **Broker stopped during a first sign-in:** the entry in
  `BROKER_STORE_PATH` has no DID yet. The next sign-in finishes it when
  the recorded app-password opens the account under the recorded handle.
  An account that password does not open belongs to somebody else and
  stays as it is.
- **Stored app-password does not decrypt:** `BLUESKY_BRIDGE_ENCRYPTION_KEY`
  changed since the entry in `BROKER_STORE_PATH` was written. The
  broker resets the password of the stored DID through the PDS admin
  API (`PDS_ADMIN_PASSWORD`), stores it encrypted with the current key
  and completes the handoff. Account, handle and posts stay.
- **social-app upstream error:** the broker forwards the upstream's
  error response.
