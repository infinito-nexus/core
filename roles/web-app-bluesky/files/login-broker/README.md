# Bluesky login-broker

OIDC to Bluesky-PDS app-password broker (variant A+ per requirement
013, web-app-bluesky per-role notes).

The broker sits behind `web-app-keycloak`'s SSO-proxy sidecar and in front of a patched build of the `@bluesky-social/social-app` web client.
On a user's first OIDC-authenticated visit, the broker:

1. Derives the handle `<label>.<PDS_HANDLE_DOMAIN>`, or `i8-<label>.<PDS_HANDLE_DOMAIN>` when the PDS answers `Reserved handle`.
   The label is the Keycloak username in lowercase, with every run of characters outside `[a-z0-9-]` replaced by a hyphen and without hyphens at its start or end.
   A username that leaves nothing gets the label `user`.
   A label shorter than 3 or longer than 18 characters cannot be a handle.
   The broker then shows a form that posts to `/sso/handle`, where the user picks a label of 3 to 18 characters from `[a-z0-9-]`.
   The label contains a hyphen, but not at its start or end, and never contains `i8-`.
2. Provisions a Bluesky PDS account via
   `com.atproto.server.createAccount` if `BROKER_STORE_PATH` holds no
   entry for the username yet, encrypts the synthesised app-password
   with **AES-256-GCM**, and records the handle, the DID and the
   ciphertext there, keyed by the Keycloak username.
3. Decrypts the stored app-password in-process and exchanges it for
   a PDS session via `com.atproto.server.createSession`.
4. Renders an HTML handoff page that drops the resulting session JWTs into `localStorage["BSKY_STORAGE"]` (the canonical `social-app` storage key), sets a short-lived `bsky_handoff_done=1` cookie, and redirects to the requested path, or to `/` after the handle form.

For subsequent requests carrying that cookie, the broker reverse-
proxies to the `social-app` upstream so the user appears to log in
to Bluesky purely via Keycloak SSO without ever seeing the
synthesised app-password.

## Environment

Only `PDS_INTERNAL_URL`, `HANDOFF_COOKIE_NAME`, `HANDOFF_COOKIE_MAX_AGE` and `INSECURE_TLS` have a default.
Without any of the others the broker does not start.

| Variable                          | Purpose                                                                   |
|-----------------------------------|---------------------------------------------------------------------------|
| `BROKER_PORT`                     | TCP port to listen on.                                                    |
| `SOCIAL_APP_URL`                  | Reverse-proxy upstream (`http://web:8100`).                               |
| `PDS_URL`                         | Public Bluesky PDS base URL (`https://api.bluesky.<domain>`), written into the browser `service` field. |
| `PDS_INTERNAL_URL`                | In-stack PDS URL for server-side XRPC calls (`http://pds:3000`); defaults to `PDS_URL` when unset.       |
| `PDS_HANDLE_DOMAIN`               | Suffix for synthesised handles (`<DOMAIN_PRIMARY>`, with `.app` in place of a final `.test`). |
| `BROKER_STORE_PATH`               | JSON file in the broker volume that maps usernames to their PDS account.  |
| `PDS_ADMIN_PASSWORD`              | PDS admin password: mints a one-use invite before every `createAccount` and resets lost passwords. |
| `BLUESKY_BRIDGE_ENCRYPTION_KEY`   | base64-encoded 32 random bytes; AES-256-GCM key.                          |
| `HANDOFF_COOKIE_NAME`             | Override the cookie name (default `bsky_handoff_done`).                   |
| `HANDOFF_COOKIE_MAX_AGE`          | Cookie lifetime in seconds (default `3300`, roughly 55 minutes).          |
| `INSECURE_TLS`                    | If `true`, skip TLS verification on outbound calls (for local CA); default is to verify. |
| `SITE_TITLE`                      | Site name on the pages the broker renders.                                |
| `OIDC_NAME_CLAIM`                 | Access token claim the broker writes as `displayName` of the `app.bsky.actor.profile` record. |

## Handle form

A visit without the handoff cookie renders the form when the user has no stored account and the derived label, with `i8-` where the PDS demands it, does not have 3 to 18 characters.
It prefills the first label `suggestLabel` (`handle.js`) builds from the username, then from the local part of the e-mail address.
While that label is too long, middle words are cut to their initial (`anna.maria.musterfrau` becomes `anna-m-musterfrau`).
The form previews the full handle `@<label>.<PDS_HANDLE_DOMAIN>` while the user types.
The input carries `minlength`, `maxlength` and `CHOSEN_LABEL_PATTERN`, which accept exactly what `chosenLabelError` accepts.
The page takes its colours, font and dark mode from the `--design-*` variables the front proxy injects.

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

The texts of the form live in `messages.js`, keyed, with `{placeholder}` tokens.

## Forwarded identity

The upstream `oauth2-proxy` MUST set `X-Forwarded-Preferred-Username` on every request that starts a handoff, and SHOULD set `X-Forwarded-Email`.
The broker keys every account on `X-Forwarded-Preferred-Username` alone and
never reads `X-Forwarded-User`, which carries the e-mail address.
A handoff without `X-Forwarded-Preferred-Username` gets HTTP 401; there is no anonymous fallback by design.

On every handoff the broker reads `OIDC_NAME_CLAIM` from `X-Forwarded-Access-Token`.
When the claim is set, the broker writes its first 64 characters as `displayName` into the user's `app.bsky.actor.profile` record and keeps the other fields of the record.
The broker removes `X-Forwarded-Access-Token` from every request it proxies to social-app.

## Failure modes

- **E-mail address already taken:** another account on the PDS uses the visitor's address.
  The user sees a plain-text error with HTTP 409 that asks for an administrator, who has to delete the old account.
- **PDS unreachable, or any other error:** the user sees a plain-text error with HTTP 500 on the handoff route.
  It names a reference, and the log of the broker holds the reason under it.
  When the PDS is back, a new visit completes the handoff.
- **Entry in `BROKER_STORE_PATH` is lost:** when the derived handle is taken and the store names no owner, the broker takes the account back only if the PDS holds the e-mail address of the visitor for it.
  Otherwise it shows the handle form, and an administrator has to give the account back.
- **Stored app-password does not decrypt:** `BLUESKY_BRIDGE_ENCRYPTION_KEY`
  changed since the entry in `BROKER_STORE_PATH` was written. The
  broker resets the password of the stored DID through the PDS admin
  API (`PDS_ADMIN_PASSWORD`), stores it encrypted with the current key
  and completes the handoff. Account, handle and posts stay.
- **social-app upstream error:** the broker forwards the upstream's error response, and answers HTTP 502 when it cannot reach the upstream.
