# 166 - The Shared Login Client Keeps Its Secret

Most applications of a deployment share one entry in Keycloak, the server that signs people in, and that entry has a secret like a key to a common front door. Until now Keycloak never asked anybody for the key, so the lock was there but nobody turned it. From now on Keycloak asks for it every time and hands out sign-in tokens only while a person is signing in, so a mistake in one place no longer opens every application at once.

## User Story

As the operator of a platform whose applications share one Keycloak client, I want Keycloak to check the secret of that client and to serve it through the authorization code flow only, so that only my applications can turn a sign-in into tokens.

## Context (2026-12-22)

- The shared client is [default.json.j2](../../roles/web-app-keycloak/templates/import/clients/default.json.j2); its id and secret are `OIDC.CLIENT.ID` and `OIDC.CLIENT.SECRET` ([11_oidc.yml](../../group_vars/all/11_oidc.yml)). It was public and offered the implicit flow, the password grant and a service account beside the code flow.
- 33 roles sign in through it, and so does the oauth2-proxy in front of every role without an OIDC client of its own. All of them are configured with the secret, and the sources read for this change show it in their token request; the live proof is the sign-in of each application below.
- Two applications did not: Odoo's stock OAuth module knows the implicit flow only, and the dashboard of Hermes sent no secret. Four Playwright suites (Keycloak, logout, MinIO, Moodle) fetched tokens with the password grant.

## Decisions (operator pick 8b5f283c72a4a8fb, 2026-12-19; do not re-litigate)

1. **Staged.** The applications that need something else than the code flow with a secret change first, then the shared client changes. Rejected: changing the shared client at once, because it would have stopped the sign-in of Odoo and Hermes; and leaving it public with a note, because the note protects nothing.

## Decisions (implementation, 2026-12-22)

1. **One pull request.** Both stages ship together, the applications first, so no released state holds one stage without the other.
2. **No exception on the shared client.** An application that cannot keep a secret or needs another grant brings its own client, as [oidc.md](../contributing/design/iam/oidc.md) describes.

## Approach

```mermaid
flowchart TD
    subgraph A["🧩 A · Consumers first"]
        A1["🔑 Hermes: own confidential client"] --> A3{"🧪 Unit and lint tests green?"}
        A2["🔁 Odoo: code flow with the secret"] --> A3
        A4["🎭 Test suites: code flow instead of password grant"] --> A3
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["🔒 B · Shared client"]
        B1["🔐 Confidential, code flow only"] --> B2["♻️ Deploy updates the client of an existing realm"]
        B2 --> B3{"🌐 Sign-in of every application green?"}
        B3 -- "🔴 no: fix" --> B1
    end
    B3 -- "🟢 yes" --> D["🏁 Review and merge"]
```

## Acceptance Criteria

### Keycloak

- [ ] The token endpoint refuses a request of the shared client without its secret and with a wrong one, and goes on to the code with the right one (`shared client: the token endpoint asks for its secret and serves only the code flow` in [test-shared-client.js](../../roles/web-app-keycloak/tests/e2e/playwright/test-shared-client.js)).
- [ ] The password grant and the client credentials grant of the shared client are refused even with the secret (same test).
- [ ] The authorization endpoint answers a request for the implicit flow with a refusal instead of a login form (`shared client: the sign-in page hands out no token directly`, same file).
- [x] No client people sign in with offers a grant beside the code flow, and Keycloak asks for every client secret the realm stores (`TestLoginClients` in [test_realm_import_json.py](../../roles/web-app-keycloak/tests/lint/python/templates/test_realm_import_json.py)).
- [x] A deploy turns the public client of an existing realm into the confidential one (`test_an_existing_public_client_becomes_confidential_without_open_grants` in [test_settings.py](../../roles/web-app-keycloak/tests/unit/python/files/realm/test_settings.py)).

### Consumers

- [x] Hermes declares its own confidential client with its own secret ([clients.json.j2](../../roles/web-app-hermes/templates/keycloak/clients.json.j2)), and `TestLoginClients` covers it.
- [x] Odoo redeems a code with the secret and accepts only a token issued to Odoo's client ([test_oidc_code_flow.py](../../roles/web-app-odoo/tests/unit/python/files/addons/auth_oauth_https/test_oidc_code_flow.py), [test_main.py](../../roles/web-app-odoo/tests/unit/python/files/addons/auth_oauth_https/controllers/test_main.py)).
- [ ] The sign-in of every application that uses the shared client passes in its Playwright suite.

### Documentation

- [x] [oidc.md](../contributing/design/iam/oidc.md) states that the shared client is confidential, serves the code flow only, and when an application brings its own client.

### Tests

- **Unit:** the Python tests named above, and [code-flow.test.js](../../roles/test-e2e-playwright/tests/unit/javascript/files/personas/utils/code-flow.test.js) for the code flow helper of the Playwright suites.
- **Integration:** n/a: the realm and its consumers meet in a deployment only.
- **E2E:** the Playwright suites of Keycloak and of every application that uses the shared client.

## Rollout

- Keycloak, Hermes and Odoo change together. Between the update of Keycloak and the update of Hermes and Odoo the sign-in of these two is interrupted; a deploy of Keycloak alone leaves it interrupted until both are deployed.
- Hermes brings a new credential, which Keycloak reads too. Provision the inventory again before the deploy ([deploy.md](../administration/deploy.md)); without the credential the deploy of Keycloak stops and names it.
- An application keeps the secret it was last deployed with. Where the secret changed since, the application needs a deploy together with Keycloak. MinIO keeps the secret of its first setup, and Jellyfin only warns when it cannot store a new one.
- A sign-in that starts on a second address of Odoo, such as its onion address, is refused once and works on the second try, because the sign-in belongs to the browser session of the main address.
