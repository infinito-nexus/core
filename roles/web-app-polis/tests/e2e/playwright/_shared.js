const { expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, performKeycloakLoginForm } = require("./personas");
const keycloakAdmin = require("./personas/utils/keycloak");

const env = {
  appBaseUrl: normalizeBaseUrl(process.env.APP_BASE_URL || ""),
  canonicalDomain: decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN),
  participation: decodeDotenvQuotedValue(process.env.POLIS_PARTICIPATION),
  adminUsername: decodeDotenvQuotedValue(process.env.ADMIN_USERNAME),
  adminPassword: decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD),
  biberUsername: decodeDotenvQuotedValue(process.env.BIBER_USERNAME),
  biberPassword: decodeDotenvQuotedValue(process.env.BIBER_PASSWORD),
  userGroupPath: decodeDotenvQuotedValue(process.env.RBAC_USER_GROUP_PATH),
  keycloakBaseUrl: normalizeBaseUrl(process.env.KEYCLOAK_BASE_URL || ""),
  realmName: decodeDotenvQuotedValue(process.env.KEYCLOAK_REALM_NAME),
  superAdminUsername: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_USERNAME),
  superAdminPassword: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_PASSWORD),
  keycloakAdminRealm: decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_REALM),
  keycloakAdminCliClientId: decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_CLI_CLIENT_ID),
};

/**
 * Args:
 *   what: the name of the step for the warning.
 *   fn: async body of the step.
 */
async function cleanUp(what, fn) {
  let timer;
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error("deadline passed")), resolveTimeout(60_000));
  });
  await Promise.race([fn(), deadline])
    .catch((error) => console.warn(`Cleanup "${what}" failed: ${error}`))
    .finally(() => clearTimeout(timer));
}

/**
 * Args:
 *   browser: the Playwright browser, used for an isolated admin context.
 *   fn: async body executed while the membership holds.
 */
async function withBiberInUserGroup(browser, fn) {
  const adminOpts = { adminRealm: env.keycloakAdminRealm, adminClientId: env.keycloakAdminCliClientId };
  const adminCtx = await browser.newContext({ ignoreHTTPSErrors: true });
  let biberAdded = false;
  try {
    biberAdded = await keycloakAdmin.keycloakAdminAddUserToGroup(
      adminCtx.request,
      env.keycloakBaseUrl,
      env.realmName,
      env.userGroupPath,
      env.biberUsername,
      env.superAdminUsername,
      env.superAdminPassword,
      adminOpts,
    );
    return await fn();
  } finally {
    if (biberAdded) {
      await cleanUp(`${env.biberUsername} leaves ${env.userGroupPath}`, () =>
        keycloakAdmin.keycloakRemoveUserFromGroupViaRest(
          adminCtx.request,
          env.keycloakBaseUrl,
          env.realmName,
          env.superAdminUsername,
          env.superAdminPassword,
          env.userGroupPath,
          env.biberUsername,
          adminOpts,
        ),
      );
    }
    await adminCtx.close();
  }
}

/**
 * Args:
 *   browser: the Playwright browser.
 *   hosts: a Set that collects the host of every request of the context.
 *   fn: async body that takes the page.
 */
async function withFreshPage(browser, hosts, fn) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  context.on("request", (request) => {
    const url = new URL(request.url());
    if (/^https?:$/.test(url.protocol)) hosts.add(url.hostname);
  });
  try {
    return await fn(await context.newPage());
  } finally {
    await context.close();
  }
}

/**
 * Args:
 *   page: a page of a context without a Keycloak session.
 *   username: the Keycloak login name.
 *   password: the Keycloak password.
 */
async function signIn(page, username, password) {
  await gotoOnion(page, `${env.appBaseUrl}/signin`, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await performKeycloakLoginForm(page, username, password);
  await expect(page.getByRole("link", { name: "sign out" }), `${username} MUST be signed in`).toBeVisible({
    timeout: resolveTimeout(60_000),
  });
}

/**
 * Args:
 *   page: a signed-in page.
 *   method: the HTTP method.
 *   path: the path below the origin.
 *   body: the JSON body, or null for none.
 *
 * Returns:
 *   `{ status, text }` of the answer.
 */
async function callWithSession(page, method, path, body) {
  return page.evaluate(
    async (request) => {
      const key = Object.keys(window.localStorage).find((name) => name.startsWith("oidc.user:"));
      const { access_token: token } = JSON.parse(window.localStorage.getItem(key));
      const response = await fetch(request.path, {
        method: request.method,
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        ...(request.body ? { body: JSON.stringify(request.body) } : {}),
      });
      return { status: response.status, text: await response.text() };
    },
    { method, path, body },
  );
}

function savesConversation(response) {
  return response.url().endsWith("/api/v3/conversations") && response.request().method() === "PUT" && response.ok();
}

/**
 * Args:
 *   page: the administrator's signed-in page.
 *   topic: the headline of the conversation.
 *   statement: the statement people vote on.
 *
 * Returns:
 *   The id of the conversation.
 */
async function createConversation(page, topic, statement) {
  await gotoOnion(page, `${env.appBaseUrl}/`, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Create new conversation" }).click();
  await page.getByRole("button", { name: "Create Conversation", exact: true }).click();
  await page.waitForURL(/\/m\/[0-9][0-9A-Za-z]+$/, { timeout: resolveTimeout(30_000) });
  const conversation = page.url().split("/m/")[1];
  const saved = page.waitForResponse(savesConversation, { timeout: resolveTimeout(30_000) });
  await page.getByTestId("topic").fill(topic);
  await page.getByTestId("topic").blur();
  await saved;
  await page.getByTestId("seed_form").fill(statement);
  await page.getByRole("button", { name: "Submit", exact: true }).first().click();
  await expect(page.getByText("Success!").first(), "the statement MUST be stored").toBeVisible({
    timeout: resolveTimeout(30_000),
  });
  return conversation;
}

/**
 * Args:
 *   page: the administrator's signed-in page.
 *   conversation: the id of the conversation.
 */
async function closeConversation(page, conversation) {
  await cleanUp(`close conversation ${conversation}`, async () => {
    await gotoOnion(page, `${env.appBaseUrl}/m/${conversation}`, { waitUntil: "domcontentloaded" });
    const open = page.getByTestId("is_active");
    if (await open.isChecked({ timeout: resolveTimeout(30_000) })) await open.click();
    await expect(open).not.toBeChecked({ timeout: resolveTimeout(30_000) });
  });
}

/**
 * Args:
 *   browser: the Playwright browser.
 *   hosts: a Set that collects the host of every request of the administrator.
 *   topic: the headline of the conversation.
 *   fn: async body that takes the administrator's signed-in page and the id of the conversation.
 */
async function withConversation(browser, hosts, topic, fn) {
  await withFreshPage(browser, hosts, async (admin) => {
    await signIn(admin, env.adminUsername, env.adminPassword);
    const conversation = await createConversation(admin, topic, "The town needs more bike lanes");
    try {
      await fn(admin, conversation);
    } finally {
      await closeConversation(admin, conversation);
    }
  });
}

/**
 * Args:
 *   page: the voter's page.
 *   conversation: the id of the conversation.
 *   choice: `agree`, `disagree` or `pass`.
 *
 * Returns:
 *   The HTTP status the server answers the vote with.
 */
async function vote(page, conversation, choice) {
  await gotoOnion(page, `${env.appBaseUrl}/${conversation}`, { waitUntil: "domcontentloaded" });
  const answer = page.waitForResponse(
    (response) => response.url().endsWith("/api/v3/votes") && response.request().method() === "POST",
    { timeout: resolveTimeout(60_000) },
  );
  await page.locator(`#${choice}Button`).click({ timeout: resolveTimeout(60_000) });
  return (await answer).status();
}

module.exports = {
  callWithSession,
  env,
  signIn,
  vote,
  withBiberInUserGroup,
  withConversation,
  withFreshPage,
};
