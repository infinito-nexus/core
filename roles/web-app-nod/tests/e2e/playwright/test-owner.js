const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const {
  assertCspInjections,
  assertCspResponseHeader,
  attachDiagnostics,
  expectNoCspViolations,
  gotoOnion,
  installCspViolationObserver,
  safeIsEnabled,
} = require("./personas");

const EVENTS_PATH = "/api/events";

function recordForeignHosts(page, platformDomain) {
  const hosts = new Set();
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (!["http:", "https:"].includes(url.protocol)) return;
    if (url.hostname !== platformDomain && !url.hostname.endsWith(`.${platformDomain}`)) hosts.add(url.hostname);
  });
  return hosts;
}

function recordAnswers(page) {
  const answers = [];
  page.on("response", (response) => {
    const type = response.headers()["content-type"] || "";
    if (type.includes("text/event-stream")) return;
    answers.push(
      response.text().then(
        (body) => `${JSON.stringify(response.headers())}\n${body}`,
        () => JSON.stringify(response.headers()),
      ),
    );
  });
  return answers;
}

async function browserState(page) {
  const storage = await page.evaluate(() => JSON.stringify([{ ...window.localStorage }, { ...window.sessionStorage }]));
  return `${JSON.stringify(await page.context().cookies())}\n${storage}\n${await page.content()}`;
}

async function expectEntry(page, shared, persona) {
  const foreignHosts = recordForeignHosts(page, shared.env.platformDomain);
  const answers = recordAnswers(page);
  const diagnostics = attachDiagnostics(page);
  await installCspViolationObserver(page);

  const landing = await shared.signIn(page, persona);
  expect(landing.status(), "the owner must reach Nod after the platform sign-in").toBe(200);
  assertCspResponseHeader(landing, "Nod");
  await assertCspInjections(page, { isEnabled: safeIsEnabled });
  const welcome = page.getByRole("heading", { name: "Nod", exact: true });
  await expect(
    welcome.or(page.getByRole("textbox")).first(),
    "the owner must see the welcome page of Nod, or the chat once it is set up",
  ).toBeVisible({ timeout: resolveTimeout(60_000) });
  await expect(page.locator("input[type=password]"), "Nod must not ask the owner for its access token").toHaveCount(0);

  const session = await shared.fetchApi(page, shared.SESSION_PATH);
  expect(session.status(), "the API must know the owner without a token from the browser").toBe(200);

  const ownHeader = await shared.fetchApi(page, shared.SESSION_PATH, { Authorization: "Bearer of-the-browser" });
  expect(ownHeader.status(), "the proxy must replace the Authorization header a browser sends").toBe(200);

  const streaming = await page.evaluate(
    ([path, timeout]) =>
      new Promise((resolve) => {
        const source = new EventSource(path);
        const settle = (result) => {
          source.close();
          resolve(result);
        };
        source.onopen = () => settle(true);
        setTimeout(() => settle(false), timeout);
      }),
    [EVENTS_PATH, resolveTimeout(30_000)],
  );
  expect(streaming, "live answers must stream through the proxy").toBe(true);

  await expectNoCspViolations(page, diagnostics, "Nod");
  expect([...foreignHosts], "the browser of the owner must load nothing from a foreign host").toEqual([]);

  const seen = [...(await Promise.all(answers)), await browserState(page), await session.text()];
  expect(
    seen.filter((text) => text.includes(shared.env.accessToken)).length,
    "the access token must appear in no answer, page, cookie or storage",
  ).toBe(0);
}

async function expectRefusal(page, shared, persona) {
  const landing = await shared.signIn(page, persona);
  expect(landing.status(), "an account that is not the owner must be refused").toBe(403);
  for (const headers of [{}, { Authorization: `Bearer ${shared.env.accessToken}` }]) {
    const session = await shared.fetchApi(page, shared.SESSION_PATH, headers);
    expect(session.status(), "the API must refuse an account that is not the owner").toBe(403);
  }
}

async function logout(page, shared) {
  const keycloakLogout = `${shared.env.oidcIssuerUrl}/protocol/openid-connect/logout`;
  await gotoOnion(page, `${shared.env.appBaseUrl}/oauth2/sign_out?rd=${encodeURIComponent(keycloakLogout)}`, {
    waitUntil: "domcontentloaded",
  });
  const confirm = page.locator("#kc-logout");
  await confirm.waitFor({ state: "visible", timeout: resolveTimeout(30_000) });
  await confirm.click({ timeout: resolveTimeout(30_000) });
  await page.waitForLoadState("domcontentloaded", { timeout: resolveTimeout(30_000) });
  await shared.openApp(page, "/");
  await shared.expectKeycloakLogin(page, "after logout the gate must ask Keycloak again");
}

async function runPersona(page, shared, persona) {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(300_000)); // Keycloak round trip, the first page of Nod and the platform logout
  expect(persona.username, "the persona must have a user name").toBeTruthy();
  expect(persona.password, "the persona must have a password").toBeTruthy();
  const enters = persona.username === shared.env.ownerUsername;
  await (enters ? expectEntry : expectRefusal)(page, shared, persona);
  await logout(page, shared);
}

exports.register = function (shared) {
  test("administrator: enters Nod as its owner and is refused otherwise -> logout", async ({ page }) => {
    await runPersona(page, shared, shared.personas.administrator);
  });

  test("biber: enters Nod as its owner and is refused otherwise -> logout", async ({ page }) => {
    await runPersona(page, shared, shared.personas.biber);
  });
};
