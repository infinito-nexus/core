/**
 * Keycloak OIDC login helpers, plus Keycloak Admin REST API helpers for
 * Playwright specs that need to manipulate group membership directly
 * (RBAC-tier tests across web-app-* roles).
 *
 *   `isAuthChain(url)`
 *     Whether a URL belongs to the oauth2-proxy / Keycloak redirect
 *     chain rather than the application itself.
 *
 *   `performKeycloakLoginForm(target, username, password, options)`
 *     Fills the Keycloak login form on `target` (a `Page` OR a
 *     `FrameLocator`) and clicks sign-in. Tolerates both the
 *     role-based selector strategy (`getByRole({ name: /username|
 *     email/i })`, etc.) and the legacy input-name selector strategy
 *     (`input[name='username']`, etc.) so iframe-embedded Keycloak
 *     forms work without branching at the call site.
 *     `options.settle` (default `true`, `Page` targets only): hold the
 *     call open until the SSO redirect chain reaches a terminal state —
 *     a URL outside `/protocol/openid-connect/`, `/login-actions/` and
 *     `/oauth2/`, a main-frame navigation response of 400 or above
 *     (oauth2-proxy denying a user it authenticated), or a closed popup.
 *     A caller may then navigate without racing an in-flight hop.
 *     `settle: false` returns right after the click.
 *
 *   `performKeycloakLogin(page, username, password, canonicalDomain)`
 *     Calls `performKeycloakLoginForm` and additionally polls the
 *     page URL until its hostname is `canonicalDomain`, asserting the
 *     OAuth2-Proxy / app callback completes.
 *
 *   `performKeycloakLoginExpectingDenial(page, username, password, canonicalDomain)`
 *     Drives the form with credentials expected to be REJECTED
 *     (insufficient privileges, forbidden role, denied app) and
 *     asserts the round-trip ends on a denial state (Keycloak error
 *     page, the same authorization endpoint with an error indicator,
 *     or a 401 / 403 on the relying party after the callback).
 *     Passes `settle: false`: a rejected login legitimately ends on a
 *     200 Keycloak error page inside the hop, which the settle
 *     predicate cannot tell apart from a stalled chain.
 *     Returns the resulting URL so callers can assert additional
 *     details if needed.
 *
 *   `keycloakAdminToken(request, keycloakBaseUrl, username, password, opts)`
 *     Password-grant token fetch against Keycloak's own bootstrap realm
 *     (default `master`/`admin-cli`, both overridable via `opts` since
 *     they are deployment-configurable, not framework constants).
 *
 *   `keycloakResolveGroupId(request, keycloakBaseUrl, realmName, accessToken, groupPath)`
 *     Resolves a group's internal id from its human-readable path.
 *
 *   `keycloakAdminAddUserToGroup(request, keycloakBaseUrl, realmName, targetGroupPath, username, adminUsername, adminPassword, opts)`
 *     Idempotent group join; returns whether this call performed it.
 *     `opts.beforeJoin` is called right before the join request, never for a
 *     user who is already a member.
 *
 *   `keycloakRemoveUserFromGroupViaRest(request, keycloakBaseUrl, realmName, adminUsername, adminPassword, groupPath, username, opts)`
 *     Group removal that leaves every other membership as it found it:
 *     groups the leave dropped besides `groupPath` are joined back, also
 *     after a failed leave, and every rejoin is attempted before one error
 *     names each failed leave or rejoin (throws on lookup failure too).
 *     `opts.keep` is a Map of group id to path the call fills with these other
 *     memberships; every group in it is joined back.
 *
 *   `keycloakAdminSetUserAttributes(request, keycloakBaseUrl, realmName, username, attributes, adminUsername, adminPassword, opts)`
 *     Writes user attributes and returns their previous values for a restore.
 *
 *   `keycloakAdminCreateUser(request, keycloakBaseUrl, realmName, user, adminUsername, adminPassword, opts)`
 *     Creates an enabled, verified user from `{ username, email, firstName, lastName, password }`
 *     and returns its id. The create is sent once, over Tor too.
 *
 *   `keycloakAdminUpdateUser(request, keycloakBaseUrl, realmName, userId, fields, adminUsername, adminPassword, opts)`
 *     Merges top-level `fields` (for example `username`) into the user.
 *
 *   `keycloakAdminDeleteUser(request, keycloakBaseUrl, realmName, userId, adminUsername, adminPassword, opts)`
 *     Deletes the user; a user that is already gone is not an error.
 */

const crypto = require("node:crypto");
const { expect } = require("@playwright/test");
const { resolveTimeout } = require("../../timeouts");
const { hostnameOf } = require("./dom");
const { apiFetchOnion, apiGetOnion } = require("./onion");

// SPOT for the role-side OIDC adapter readiness contract. A role whose
// `templates/javascript/oidc.js.j2` wraps its Login link in a JS click
// handler (e.g. `keycloak.login()` with PKCE) MUST set this flag on
// `window` to `false` before the Login link renders and to `true` after
// the click interceptor is wired, so persona helpers can click the link
// without racing the adapter.
const OIDC_LOGIN_READY_FLAG = "__oidcLoginReady";

const OIDC_TRIGGER_NAME = /sso|oidc|openid|single[\s-]?sign/i;

// Keycloak's end-session URL also contains `openid-connect`; a page that
// renders a hidden Logout item before its Login link would otherwise pin
// `.first()` to the hidden Logout item until the probe times out.
const OIDC_ENTRY_SELECTOR = [
  "a[href*='openid_connect' i]:not([href*='logout' i])",
  "a[href*='openid-connect' i]:not([href*='logout' i])",
  "a[href*='/auth/auth/' i]:not([href*='logout' i])",
  "a[data-href*='oidc' i]:not([data-href*='logout' i])",
  "a[data-href*='openid' i]:not([data-href*='logout' i])",
  "form[action*='openid' i] button",
  "form[action*='oidc' i]:not([action*='logout' i]) button",
  "a[data-testid*='oidc' i]",
  "button[data-testid*='oidc' i]",
  "button[name='oauth2_button']",
].join(", ");

const SSO_HOP = /\/protocol\/openid-connect\/|\/login-actions\/|\/oauth2\//;

function isPage(target) {
  return typeof target.url === "function" && typeof target.on === "function";
}

function watchFailedNavigations(page) {
  const state = { failedUrl: "" };
  const onResponse = (response) => {
    if (response.status() < 400) return;
    if (!response.request().isNavigationRequest()) return;
    state.failedUrl = response.url();
  };
  page.on("response", onResponse);
  return { state, stop: () => page.off("response", onResponse) };
}

async function settleSsoChain(page, state) {
  const probe = () => {
    const url = page.url();
    if (page.isClosed() || url.split("#")[0] === state.failedUrl || !SSO_HOP.test(url)) return "settled";
    return url;
  };

  await expect
    .poll(probe, {
      timeout: resolveTimeout(60_000),
      message:
        "Expected the Keycloak SSO redirect chain to settle: a URL outside /protocol/openid-connect/, " +
        "/login-actions/ and /oauth2/, a main-frame navigation response of 400 or above, or a closed popup",
    })
    .toBe("settled");

  if (page.isClosed()) return;
  await page.waitForLoadState("domcontentloaded", { timeout: resolveTimeout(30_000) }).catch((error) => {
    if (!page.isClosed()) throw error;
  });
}

async function performKeycloakLoginForm(target, username, password, { settle = true } = {}) {
  const usernameField = target
    .getByRole("textbox", { name: /username|email/i })
    .or(target.locator("input[name='username'], input#username"))
    .first();
  const passwordField = target
    .getByRole("textbox", { name: /^password$/i })
    .or(target.locator("input[name='password'], input#password"))
    .first();
  const signInButton = target
    .getByRole("button", { name: /sign in|login|log in/i })
    .or(target.locator("input#kc-login, button#kc-login, button[type='submit'], input[type='submit']"))
    .first();

  await usernameField.waitFor({ state: "visible", timeout: resolveTimeout(60_000) });
  await usernameField.fill(username);
  await usernameField.press("Tab").catch(() => {});
  await passwordField.fill(password);

  const page = settle && isPage(target) ? target : null;
  if (!page) {
    await signInButton.click({ timeout: resolveTimeout(30_000) });
    return;
  }

  const watcher = watchFailedNavigations(page);
  try {
    await signInButton.click({ timeout: resolveTimeout(30_000) });
    await settleSsoChain(page, watcher.state);
  } finally {
    watcher.stop();
  }
}

async function performKeycloakLogin(page, username, password, canonicalDomain) {
  await performKeycloakLoginForm(page, username, password);

  await expect
    .poll(() => hostnameOf(page.url()), {
      timeout: resolveTimeout(60_000),
      message: `Expected redirect back to ${canonicalDomain} after Keycloak login`,
    })
    .toBe(canonicalDomain);
}

// Click a role's in-app Login link to start the OIDC chain. Waits for
// the role's adapter to signal readiness (OIDC_LOGIN_READY_FLAG) before
// clicking, so the click hits the JS-wrapped handler (which stores
// PKCE state) and not the raw `href` (which would skip PKCE and break
// the post-login token exchange on PKCE-enforced clients). Roles that
// never declare the flag only wait for the page's load event. Returns the
// Page that reached `openid-connect/auth` — the opener, or the popup for
// roles that hand the IdP off via `window.open` — else null.
//
// The persona MUST pass `strictLink` (exact-match locator, e.g. accessible
// name `^\s*login\s*$/i`) AND `looseLink` (substring locator). The helper
// prefers the strict match — that targets the role's OWN Login button
// (e.g. nextcloud's plain `<a>Login</a>`) — and only falls back to the
// loose match when no strict candidate is visible. Without this two-pass
// approach, `sys-front-inj-all`-injected dashboard navbars in oauth2-proxy
// roles trap the substring match and redirect the persona to the dashboard
// flow instead of the role's own auth chain.
async function clickOidcLoginLink(page, strictLink, looseLink) {
  for (let attempt = 0; attempt < 2; attempt += 1) {
    let oidcLink = page.locator(OIDC_ENTRY_SELECTOR).first();
    if (attempt > 0) {
      oidcLink = oidcLink
        .or(page.getByRole("button", { name: OIDC_TRIGGER_NAME }))
        .or(page.getByRole("link", { name: OIDC_TRIGGER_NAME }))
        .first();
    }
    const oidcVisible = await oidcLink
      .waitFor({ state: "visible", timeout: resolveTimeout(5_000) })
      .then(() => true)
      .catch(() => false);

    let loginLink = oidcLink;
    if (!oidcVisible) {
      const strictVisible = await strictLink
        .waitFor({ state: "visible", timeout: resolveTimeout(20_000) })
        .then(() => true)
        .catch(() => false);
      loginLink = strictVisible ? strictLink : looseLink;
      if (!strictVisible) {
        const looseVisible = await loginLink
          .waitFor({ state: "visible", timeout: resolveTimeout(5_000) })
          .then(() => true)
          .catch(() => false);
        if (!looseVisible) return null;
      }
    }

    await page.waitForLoadState("load", { timeout: resolveTimeout(15_000) }).catch(() => {});
    await page
      .waitForFunction(
        (flag) => window[flag] !== false,
        OIDC_LOGIN_READY_FLAG,
        { timeout: resolveTimeout(15_000) },
      )
      .catch(() => {});
    const urlBeforeClick = page.url();
    const reachedIdp = (candidate) =>
      candidate
        .waitForURL(/openid-connect\/auth/, { timeout: resolveTimeout(15_000) })
        .then(() => candidate);
    const popupPromise = page
      .waitForEvent("popup", { timeout: resolveTimeout(15_000) })
      .then(reachedIdp);
    await loginLink.click({ timeout: resolveTimeout(30_000) }).catch(() => {});
    const authPage = await Promise.any([reachedIdp(page), popupPromise]).catch(
      () => null,
    );
    if (authPage) return authPage;
    if (page.url().includes("openid-connect/auth")) return page;
    if (page.url() === urlBeforeClick) return null;
  }
  return null;
}

async function performKeycloakLoginExpectingDenial(page, username, password, canonicalDomain) {
  await performKeycloakLoginForm(page, username, password, { settle: false });

  await page.waitForLoadState("domcontentloaded", { timeout: resolveTimeout(60_000) }).catch(() => {});

  const finalUrl = page.url();
  const denied =
    /access[\s_-]?denied|forbidden|not[\s_-]?authori[sz]ed|unauthori[sz]ed/i.test(
      await page.content().catch(() => ""),
    ) ||
    /openid-connect\/auth/.test(finalUrl) ||
    hostnameOf(finalUrl) !== canonicalDomain;

  expect(
    denied,
    `Expected ${username} to be DENIED at ${canonicalDomain} after Keycloak login (got URL ${finalUrl})`,
  ).toBe(true);

  return finalUrl;
}

const UNAUTHORIZED = 401;

function isAuthChain(url) {
  return /\/oauth2\/|\/realms\/|\/protocol\/openid-connect\//.test(url || "");
}

async function keycloakAdminToken(
  request,
  keycloakBaseUrl,
  username,
  password,
  { adminRealm = "master", adminClientId = "admin-cli" } = {},
) {
  const tokenResp = await apiFetchOnion(
    request,
    `${keycloakBaseUrl}/realms/${encodeURIComponent(adminRealm)}/protocol/openid-connect/token`,
    {
      method: "POST",
      form: {
        client_id: adminClientId,
        grant_type: "password",
        username,
        password,
      },
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
    },
  );
  if (!tokenResp.ok()) {
    throw new Error(
      `Keycloak admin token request failed: ${tokenResp.status()} ${await tokenResp.text()}`,
    );
  }
  const json = await tokenResp.json();
  if (!json.access_token) {
    throw new Error("Keycloak admin token response missing access_token");
  }
  return json.access_token;
}

// Resolves a group's internal Keycloak id from its human-readable path
// (e.g. "/roles/web-app-wazuh/administrator"). Tries the direct
// group-by-path admin endpoint first, since it is a single request; some
// Keycloak versions 404 that endpoint for paths containing certain
// characters, so on failure this falls back to walking the group tree one
// path segment at a time (list top-level groups filtered by name, then
// each subsequent segment's children), matching by exact name at each
// depth, and returns the id of the final matched segment.
async function keycloakResolveGroupId(request, keycloakBaseUrl, realmName, accessToken, groupPath) {
  const headers = { Authorization: `Bearer ${accessToken}` };
  const trimmed = groupPath.replace(/^\//, "");
  const byPath = await apiGetOnion(
    request,
    `${keycloakBaseUrl}/admin/realms/${encodeURIComponent(realmName)}/group-by-path/${trimmed}`,
    { headers },
  );
  if (byPath.ok()) {
    const group = await byPath.json();
    if (group?.id) return group.id;
  }
  const segments = trimmed.split("/").filter((s) => s !== "");
  if (segments.length === 0) {
    throw new Error(`Empty Keycloak group path: ${groupPath}`);
  }
  let parentId = null;
  for (let i = 0; i < segments.length; i++) {
    const wanted = segments[i];
    const url =
      parentId === null
        ? `${keycloakBaseUrl}/admin/realms/${realmName}/groups?max=500&search=${encodeURIComponent(wanted)}`
        : `${keycloakBaseUrl}/admin/realms/${realmName}/groups/${parentId}/children?max=500`;
    const resp = await apiGetOnion(request, url, { headers });
    if (!resp.ok()) {
      throw new Error(
        `Keycloak groups lookup failed at segment ${i} (${wanted}): ${resp.status()} ${await resp.text()}`,
      );
    }
    const items = await resp.json();
    let match;
    if (parentId === null) {
      // The top-level search endpoint returns full subtrees, not just
      // direct matches, so walk each returned tree looking for `wanted`
      // at depth 0 only - a same-named descendant deeper in the tree
      // MUST NOT be mistaken for the top-level segment.
      const walk = (nodes, depth) => {
        for (const n of nodes) {
          if (depth === 0 && n.name === wanted) return n;
          if (n.subGroups && n.subGroups.length) {
            const r = walk(n.subGroups, depth - 1);
            if (r) return r;
          }
        }
        return null;
      };
      match = walk(items, 0);
    } else {
      match = items.find((n) => n.name === wanted) || null;
    }
    if (!match) {
      throw new Error(`Keycloak group "${groupPath}" not found while resolving segment "${wanted}"`);
    }
    parentId = match.id;
  }
  return parentId;
}

/**
 * Args:
 *   request: the APIRequestContext that carries the calls.
 *   keycloakBaseUrl: base URL of the Keycloak server.
 *   adminUsername: name of the administrator.
 *   adminPassword: password of the administrator.
 *   opts: realm and client of the administrator, as `keycloakAdminToken` takes them.
 *
 * Returns:
 *   `accessToken`, the first admin token, and `admin`, a request whose `fetch` sends the current admin token and answers a 401 with one repeat under a fresh token.
 */
async function keycloakAdminSession(request, keycloakBaseUrl, adminUsername, adminPassword, opts) {
  const login = () => keycloakAdminToken(request, keycloakBaseUrl, adminUsername, adminPassword, opts);
  const accessToken = await login();
  let current = accessToken;
  const send = (url, init) =>
    request.fetch(url, { ...init, headers: { ...init.headers, Authorization: `Bearer ${current}` } });
  const fetch = async (url, init) => {
    const response = await send(url, init);
    if (response.status() !== UNAUTHORIZED) return response;
    current = await login();
    return send(url, init);
  };
  return { accessToken, admin: { fetch } };
}

// Adds `username` to the group at `targetGroupPath`, fetching its own
// admin token internally. Returns true when this call performed the join
// (caller MUST tear down), false when the user was already a member
// (caller MUST NOT remove it, since removal would then affect membership
// this call did not grant).
async function keycloakAdminAddUserToGroup(
  request,
  keycloakBaseUrl,
  realmName,
  targetGroupPath,
  username,
  adminUsername,
  adminPassword,
  opts = {},
) {
  const { accessToken, admin } = await keycloakAdminSession(request, keycloakBaseUrl, adminUsername, adminPassword, opts);

  const userResp = await apiGetOnion(
    admin,
    `${keycloakBaseUrl}/admin/realms/${realmName}/users?username=${encodeURIComponent(username)}&exact=true`,
  );
  if (!userResp.ok()) {
    throw new Error(`Keycloak user lookup failed: ${userResp.status()} ${await userResp.text()}`);
  }
  const users = await userResp.json();
  const user = users.find((u) => u.username === username);
  if (!user) {
    throw new Error(`Keycloak user "${username}" not found`);
  }

  const groupId = await keycloakResolveGroupId(admin, keycloakBaseUrl, realmName, accessToken, targetGroupPath);

  const memberResp = await apiGetOnion(
    admin,
    `${keycloakBaseUrl}/admin/realms/${realmName}/users/${user.id}/groups?max=500`,
  );
  if (!memberResp.ok()) {
    throw new Error(`Keycloak user-groups lookup failed: ${memberResp.status()} ${await memberResp.text()}`);
  }
  const currentGroups = await memberResp.json();
  if (currentGroups.some((g) => g.id === groupId || g.path === targetGroupPath)) {
    return false;
  }

  opts.beforeJoin?.();
  const joinResp = await apiFetchOnion(
    admin,
    `${keycloakBaseUrl}/admin/realms/${realmName}/users/${user.id}/groups/${groupId}`,
    { method: "PUT" },
  );
  if (!joinResp.ok()) {
    throw new Error(
      `Keycloak join-group failed (user=${username}, group=${targetGroupPath}): ${joinResp.status()} ${await joinResp.text()}`,
    );
  }
  return true;
}

async function keycloakRemoveUserFromGroupViaRest(
  request,
  keycloakBaseUrl,
  realmName,
  adminUsername,
  adminPassword,
  groupPath,
  username,
  opts = {},
) {
  const { accessToken, admin } = await keycloakAdminSession(request, keycloakBaseUrl, adminUsername, adminPassword, opts);

  const userResp = await apiGetOnion(
    admin,
    `${keycloakBaseUrl}/admin/realms/${realmName}/users?username=${encodeURIComponent(username)}&exact=true`,
  );
  if (!userResp.ok()) {
    throw new Error(`Keycloak user lookup failed: ${userResp.status()} ${await userResp.text()}`);
  }
  const users = await userResp.json();
  const user = users.find((u) => u.username === username);
  if (!user) {
    throw new Error(`Keycloak user "${username}" not found`);
  }

  const groupId = await keycloakResolveGroupId(admin, keycloakBaseUrl, realmName, accessToken, groupPath);
  const membershipUrl = `${keycloakBaseUrl}/admin/realms/${realmName}/users/${user.id}/groups`;
  const memberships = async () => {
    const resp = await apiGetOnion(admin, `${membershipUrl}?max=500`);
    if (!resp.ok()) {
      throw new Error(`Keycloak user-groups lookup failed: ${resp.status()} ${await resp.text()}`);
    }
    return resp.json();
  };

  const attempt = async (label, call) => {
    try {
      const resp = await call();
      return resp.ok() ? null : `${label} answered ${resp.status()} ${await resp.text()}`;
    } catch (error) {
      return `${label} raised ${error}`;
    }
  };

  const keep = opts.keep ?? new Map();
  for (const group of await memberships()) keep.set(group.id, group.path);
  keep.delete(groupId);
  const failures = [];
  const leaveFailure = await attempt(`leave ${groupPath}`, () =>
    apiFetchOnion(admin, `${membershipUrl}/${groupId}`, { method: "DELETE" }),
  );
  if (leaveFailure) failures.push(leaveFailure);

  // Keycloak 26.8.2 GroupLDAPStorageMapper.leaveGroup drops the same-named role group of every app, even on a leave that then fails (roles/web-app-keycloak/README.md, LDAP group leave); joins do not cascade, so every collateral membership is joined back.
  const kept = new Set((await memberships().catch(() => [])).map((group) => group.id));
  for (const [id, path] of [...keep].filter(([known]) => !kept.has(known))) {
    const rejoinFailure = await attempt(`rejoin ${path}`, () =>
      apiFetchOnion(admin, `${membershipUrl}/${id}`, { method: "PUT" }),
    );
    if (rejoinFailure) failures.push(rejoinFailure);
  }
  if (failures.length > 0) {
    throw new Error(`Keycloak leave-group of ${username} from ${groupPath} failed: ${failures.join("; ")}`);
  }
}

async function keycloakAdminSetUserAttributes(
  request,
  keycloakBaseUrl,
  realmName,
  username,
  attributes,
  adminUsername,
  adminPassword,
  opts = {},
) {
  const { admin } = await keycloakAdminSession(request, keycloakBaseUrl, adminUsername, adminPassword, opts);
  const lookupResp = await apiGetOnion(
    admin,
    `${keycloakBaseUrl}/admin/realms/${realmName}/users?username=${encodeURIComponent(username)}&exact=true`,
  );
  if (!lookupResp.ok()) {
    throw new Error(`Keycloak user lookup failed: ${lookupResp.status()} ${await lookupResp.text()}`);
  }
  const match = (await lookupResp.json()).find((u) => u.username === username);
  if (!match) {
    throw new Error(`Keycloak user "${username}" not found`);
  }
  const userUrl = `${keycloakBaseUrl}/admin/realms/${realmName}/users/${match.id}`;
  const userResp = await apiGetOnion(admin, userUrl);
  if (!userResp.ok()) {
    throw new Error(`Keycloak user read failed: ${userResp.status()} ${await userResp.text()}`);
  }
  const user = await userResp.json();
  const current = user.attributes || {};
  const previous = Object.fromEntries(Object.keys(attributes).map((key) => [key, current[key] || []]));
  const merged = { ...current };
  for (const [key, value] of Object.entries(attributes)) {
    merged[key] = Array.isArray(value) ? value : [value];
  }
  const putResp = await apiFetchOnion(admin, userUrl, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    data: { ...user, attributes: merged },
  });
  if (!putResp.ok()) {
    throw new Error(
      `Keycloak user attribute update failed (user=${username}): ${putResp.status()} ${await putResp.text()}`,
    );
  }
  return previous;
}

async function keycloakAdminHeaders(request, keycloakBaseUrl, adminUsername, adminPassword, opts) {
  const accessToken = await keycloakAdminToken(request, keycloakBaseUrl, adminUsername, adminPassword, opts);
  return { Authorization: `Bearer ${accessToken}`, "Content-Type": "application/json" };
}

async function keycloakAdminCreateUser(request, keycloakBaseUrl, realmName, user, adminUsername, adminPassword, opts = {}) {
  const headers = await keycloakAdminHeaders(request, keycloakBaseUrl, adminUsername, adminPassword, opts);
  const usersUrl = `${keycloakBaseUrl}/admin/realms/${realmName}/users`;
  const createResp = await request.post(usersUrl, {
    headers,
    data: {
      username: user.username,
      email: user.email,
      firstName: user.firstName,
      lastName: user.lastName,
      enabled: true,
      emailVerified: true,
      credentials: [{ type: "password", value: user.password, temporary: false }],
    },
    timeout: resolveTimeout(30_000),
  });
  if (createResp.status() !== 201) {
    throw new Error(`Keycloak user create failed (user=${user.username}): ${createResp.status()} ${await createResp.text()}`);
  }
  const location = createResp.headers().location || "";
  const id = location.split("/").pop();
  if (!id) {
    throw new Error(`Keycloak user create for ${user.username} returned no Location header`);
  }
  return id;
}

async function keycloakAdminUpdateUser(request, keycloakBaseUrl, realmName, userId, fields, adminUsername, adminPassword, opts = {}) {
  const { admin } = await keycloakAdminSession(request, keycloakBaseUrl, adminUsername, adminPassword, opts);
  const userUrl = `${keycloakBaseUrl}/admin/realms/${realmName}/users/${userId}`;
  const readResp = await apiGetOnion(admin, userUrl, { timeout: resolveTimeout(30_000) });
  if (!readResp.ok()) {
    throw new Error(`Keycloak user read failed (id=${userId}): ${readResp.status()} ${await readResp.text()}`);
  }
  const putResp = await apiFetchOnion(admin, userUrl, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    data: { ...(await readResp.json()), ...fields },
    timeout: resolveTimeout(30_000),
  });
  if (!putResp.ok()) {
    throw new Error(`Keycloak user update failed (id=${userId}): ${putResp.status()} ${await putResp.text()}`);
  }
}

async function keycloakAdminDeleteUser(request, keycloakBaseUrl, realmName, userId, adminUsername, adminPassword, opts = {}) {
  const headers = await keycloakAdminHeaders(request, keycloakBaseUrl, adminUsername, adminPassword, opts);
  const deleteResp = await apiFetchOnion(request, `${keycloakBaseUrl}/admin/realms/${realmName}/users/${userId}`, {
    method: "DELETE",
    headers,
    timeout: resolveTimeout(30_000),
  });
  if (!deleteResp.ok() && deleteResp.status() !== 404) {
    throw new Error(`Keycloak user delete failed (id=${userId}): ${deleteResp.status()} ${await deleteResp.text()}`);
  }
}

/**
 * Args:
 *   tag: lowercase letters only, at most 8 characters.
 *
 * Returns:
 *   A fresh username the realm's profile pattern accepts: the tag plus six random characters from a-f and 1-9.
 */
function realmUsername(tag) {
  return `${tag}${crypto.randomBytes(3).toString("hex").replace(/0/g, "z")}`;
}

module.exports = {
  OIDC_LOGIN_READY_FLAG,
  realmUsername,
  isAuthChain,
  performKeycloakLoginForm,
  performKeycloakLogin,
  clickOidcLoginLink,
  performKeycloakLoginExpectingDenial,
  keycloakAdminToken,
  keycloakResolveGroupId,
  keycloakAdminAddUserToGroup,
  keycloakRemoveUserFromGroupViaRest,
  keycloakAdminSetUserAttributes,
  keycloakAdminCreateUser,
  keycloakAdminUpdateUser,
  keycloakAdminDeleteUser,
};
