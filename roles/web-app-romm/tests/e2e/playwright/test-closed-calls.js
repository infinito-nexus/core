const { randomUUID } = require("crypto");
const { test, expect } = require("@playwright/test");

const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const ACCOUNT_CALLS = ["/users", "/users/invite-link", "/users/register", "/forgot-password", "/reset-password"];
const COVER = "/assets/romm/resources/roms/0/cover/small.webp";

exports.register = function (shared) {
  const { env } = shared;

  test("accounts: not even an administrator creates an account or a reset link past the platform", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    await shared.signInWithBreakglass(page);

    const answers = await Promise.all(ACCOUNT_CALLS.map((path) => shared.api(page, "POST", path, {})));
    expect(answers.map((answer) => answer.status())).toEqual(ACCOUNT_CALLS.map(() => 403));
  });

  test("accounts: not even an administrator gives a person a password of RomM", async ({ page, request }) => {
    skipUnlessServiceEnabled("sso");
    await shared.signInWithBreakglass(page);

    const people = await (await shared.api(page, "GET", "/users")).json();
    const person = people.find((user) => user.username !== shared.breakglass.username);
    expect(person, "the sync must have created an account for the platform administrator").toBeDefined();

    const kept = await shared.putForm(page, `/users/${person.id}`, { enabled: "true" });
    expect(kept.status(), "the call itself must be open to an administrator").toBe(200);

    const password = randomUUID();
    const change = await shared.putForm(page, `/users/${person.id}`, { password });
    expect(change.status(), "RomM must refuse the new password").toBe(403);

    const credentials = Buffer.from(`${person.username}:${password}`).toString("base64");
    const signIn = await request.post(`${env.baseUrl}/api/login`, {
      headers: { authorization: `Basic ${credentials}` },
      timeout: resolveTimeout(30_000),
    });
    expect(signIn.status(), "the password must not open a session").toBe(401);
  });

  test("covers: a picture of the library needs a session", async ({ page }) => {
    expect((await page.request.get(`${env.baseUrl}${COVER}`)).status(), "a stranger must not reach the pictures").toBe(401);
    await shared.signIn(page, shared.administrator);
    expect((await page.request.get(`${env.baseUrl}${COVER}`)).status(), "a session must pass the check").toBe(404);
  });
};
