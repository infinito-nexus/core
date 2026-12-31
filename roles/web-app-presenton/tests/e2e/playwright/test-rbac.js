const { test, expect } = require("@playwright/test");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const {
  apiGetOnion,
  decodeDotenvQuotedValue,
  gotoOnion,
  keycloakAdminAddUserToGroup,
  keycloakRemoveUserFromGroupViaRest,
  normalizeBaseUrl,
  performKeycloakLoginExpectingDenial,
} = require("./personas");
const { env, PRESENTATIONS, USERS, callApi, cleanUp, createPresentation, removePresentation, signIn } = require("./_shared");

const keycloak = {
  baseUrl: normalizeBaseUrl(process.env.KEYCLOAK_BASE_URL),
  realm: decodeDotenvQuotedValue(process.env.KEYCLOAK_REALM_NAME),
  username: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_USERNAME),
  password: decodeDotenvQuotedValue(process.env.SUPER_ADMIN_PASSWORD),
  options: {
    adminRealm: decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_REALM),
    adminClientId: decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_CLI_CLIENT_ID),
  },
};
const userGroupPath = decodeDotenvQuotedValue(process.env.RBAC_USER_GROUP_PATH);

test.use({ ignoreHTTPSErrors: true });

async function withBiberInUserGroup(request, visit) {
  const added = await keycloakAdminAddUserToGroup(
    request,
    keycloak.baseUrl,
    keycloak.realm,
    userGroupPath,
    env.biberUsername,
    keycloak.username,
    keycloak.password,
    keycloak.options,
  );
  try {
    await visit();
  } finally {
    if (added) {
      await cleanUp(
        `biber from ${userGroupPath}`,
        keycloakRemoveUserFromGroupViaRest(
          request,
          keycloak.baseUrl,
          keycloak.realm,
          keycloak.username,
          keycloak.password,
          userGroupPath,
          env.biberUsername,
          keycloak.options,
        ),
      );
    }
  }
}

test("biber: the gate refuses a person without a role group", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(120_000)); // slowest step: the Keycloak round trip

  await gotoOnion(page, `${env.appBaseUrl}/`, { waitUntil: "domcontentloaded" });
  await performKeycloakLoginExpectingDenial(page, env.biberUsername, env.biberPassword, env.canonicalDomain);

  const answer = await apiGetOnion(page.request, `${env.appBaseUrl}${PRESENTATIONS}/all`, {
    failOnStatusCode: false,
    maxRedirects: 0,
    timeout: resolveTimeout(30_000),
  });
  expect(answer.status(), "a refused person must not reach the presentations").not.toBe(200);
});

test("biber: a member of the user group works apart from the administrator", async ({ browser, page, request }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(300_000)); // slowest step: two Keycloak round trips

  await signIn(page, env.adminUsername, env.adminPassword);
  const drafts = `${PRESENTATIONS}/all?include_slides=false`;
  const id = await createPresentation(page, "Only the administrator may read this draft.");
  try {
    const listed = await callApi(page, "GET", drafts);
    expect(JSON.stringify(listed.json), "the list must name the owner's new presentation").toContain(id);

    await withBiberInUserGroup(request, async () => {
      const context = await browser.newContext({ ignoreHTTPSErrors: true });
      try {
        const biber = await context.newPage();
        const account = await signIn(biber, env.biberUsername, env.biberPassword);
        expect(account.role, "the user group must not grant Presenton's administrator role").toBe("user");

        const own = await callApi(biber, "GET", drafts);
        expect(own.status, "a group member must reach the own presentations").toBe(200);
        expect(JSON.stringify(own.json), "the own list must not name a foreign presentation").not.toContain(id);

        const foreign = await callApi(biber, "GET", `${PRESENTATIONS}/${id}`);
        expect(foreign.status, "a foreign presentation must not open").toBe(404);

        const users = await callApi(biber, "GET", USERS);
        expect(users.status, "a group member must not reach the user administration").toBe(403);

        const build = await biber.evaluate(() => document.documentElement.innerHTML.match(/\\"b\\":\\"([^\\]+)\\"/)[1]);
        for (const path of ["/api/v1/auth/login", `/_next/data/${build}/api/v1/auth/login.json`]) {
          const guess = await callApi(biber, "POST", path, { username: env.adminUsername, password: env.adminPassword });
          expect(guess.status, `${path} must not tell whether a password is right`).toBe(404);
        }
      } finally {
        await context.close();
      }
    });
  } finally {
    await removePresentation(page, id);
  }
});
