const { test, expect } = require("@playwright/test");

const { apiFetchOnion, apiGetOnion, gotoOnion, isOnionUrl, performKeycloakLoginForm } = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { probeForgedIdentity } = require("./personas/utils/forged-identity");
const { isServiceEnabled, skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const REFUSED = [301, 302, 303, 307, 308, 401, 403];
const CLOSED_PATHS = [
  "/",
  "/index.html",
  "/api/sessions",
  "/api/config",
  "/api/env",
  "/api/profiles/sessions/sidebar",
  "/api/fs/read-data-url?path=/opt/data/config.yaml",
];
const CLOSED_WRITES = ["/api/chat/file-upload", "/api/webapp/socket-ticket"];
const OPEN_WRITE = "/api/webapp/socket-ticket?socket=gateway";
const FILE_BYTES = 16 * 1024 * 1024;
const PICTURE = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
  "base64",
);

const ASSISTANT = "[data-slot='aui_assistant-message-content']";
const PERSON = "[data-slot='aui_user-message-root']";
const TALK_TIMEOUT_MS = 180_000;

function hostOf(address) {
  try {
    return new URL(address).hostname;
  } catch {
    return "";
  }
}

function withoutSpace(text) {
  return text.replace(/\s+/g, "");
}

/**
 * Args:
 *   shared: helpers of `_shared.js`.
 *   host: name of a host the browser reached.
 *
 * Returns:
 *   Whether the host belongs to this platform.
 */
function isOwnHost(shared, host) {
  if (host === "" || `.${host}`.endsWith(`.${shared.env.platformDomain}`)) return true;
  return isOnionUrl(shared.env.baseUrl) && isOnionUrl(`https://${host}`);
}

/**
 * Args:
 *   page: signed-in Playwright page.
 *   file: `{ name, mimeType, buffer }` a person picks from the disk.
 *
 * Returns:
 *   The status the upload was answered with.
 */
async function attach(page, file) {
  await page.getByRole("button", { name: "Add files or links", exact: true }).click();
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser", { timeout: resolveTimeout(30_000) }),
    page.getByRole("menuitem", { name: "Files and photos" }).click(),
  ]);
  const [answer] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.request().method() === "POST" && new URL(response.url()).pathname === "/api/chat/file-upload",
      { timeout: resolveTimeout(120_000) },
    ),
    chooser.setFiles(file),
  ]);
  return answer.status();
}

exports.register = function (shared) {
  test("guest: the Webapp hands an anonymous visitor to a sign-in page", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    await forgetSessions(page.context());
    const response = await gotoOnion(page, `${shared.env.baseUrl}/`);
    expect(response.status(), "Expected the sign-in page to answer without a server error").toBeLessThan(500);
    await expect(
      page.locator("form.provider-form, a.provider-btn, #kc-form-login").first(),
      "Expected a sign-in form or an identity provider button",
    ).toBeVisible({ timeout: resolveTimeout(60_000) });
    await expect(page.locator("#root"), "Expected no page of the Webapp without a session").toHaveCount(0);
  });

  test("guest: no page, file or API path of the Webapp opens without a sign-in", async ({ request }) => {
    skipUnlessServiceEnabled("webui");
    const options = { maxRedirects: 0, timeout: resolveTimeout(30_000) };
    for (const path of CLOSED_PATHS) {
      const answer = await apiGetOnion(request, `${shared.env.baseUrl}${path}`, options);
      expect(REFUSED, `${path} without a session`).toContain(answer.status());
    }
    for (const path of CLOSED_WRITES) {
      const answer = await apiFetchOnion(request, `${shared.env.baseUrl}${path}`, { ...options, method: "POST" });
      expect(REFUSED, `${path} without a session`).toContain(answer.status());
    }
  });

  test("guest: a forged identity header opens nothing", async ({ request }) => {
    skipUnlessServiceEnabled("webui");
    const probes = await probeForgedIdentity(request, {
      baseUrl: shared.env.baseUrl,
      paths: ["/", "/api/sessions"],
      identity: {
        username: shared.env.adminUsername,
        email: `${shared.env.adminUsername}@${shared.env.canonicalDomain}`,
        groups: "/roles/web-app-hermes/administrator",
      },
      prometheusIntegration: false,
    });
    for (const probe of probes) {
      expect(REFUSED, `${probe.path} with a forged identity`).toContain(probe.status);
    }
  });

  test("administrator: past the gate the Webapp still opens no socket and no session without its own sign-in", async ({
    page,
  }) => {
    skipUnlessServiceEnabled("webui");
    await shared.openSignIn(page);
    const sessions = await apiGetOnion(page.request, `${shared.env.baseUrl}/api/sessions`, {
      maxRedirects: 0,
      timeout: resolveTimeout(30_000),
    });
    expect(REFUSED, "Expected the Webapp to refuse a request without its own session").toContain(sessions.status());
    const opened = await page.evaluate(
      (deadline) =>
        new Promise((resolve) => {
          const socket = new WebSocket(`${window.location.origin.replace(/^http/, "ws")}/api/ws?native_dial=browser`);
          let answered = false;
          socket.addEventListener("message", () => {
            answered = true;
          });
          socket.addEventListener("close", () => resolve(answered));
          setTimeout(() => resolve(answered || socket.readyState !== WebSocket.CLOSED), deadline);
        }),
      resolveTimeout(10_000),
    );
    expect(opened, "Expected the socket of the Webapp to refuse a browser without a session in time").toBe(false);
  });

  test("administrator: only the sign-in ways of this deployment are offered", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    await shared.openSignIn(page);
    const answer = await apiGetOnion(page.request, `${shared.env.baseUrl}/api/status`, {
      timeout: resolveTimeout(30_000),
    });
    const status = await answer.json();
    expect(status.auth_required, "Expected the Webapp to demand a sign-in").toBe(true);
    const secureRealm = isServiceEnabled("sso") && String(process.env.OIDC_ISSUER_URL).includes("https://");
    expect([...status.auth_providers].sort()).toEqual(secureRealm ? ["basic", "self-hosted"] : ["basic"]);
  });

  test("administrator: the Webapp refuses the password of the platform administrator", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    await shared.openSignIn(page);
    const form = page.locator("form.provider-form");
    await form.locator("input[name='username']").fill(shared.env.adminUsername);
    await form.locator("input[name='password']").fill(shared.env.adminPassword);
    const [attempt] = await Promise.all([
      page.waitForResponse((response) => response.url().endsWith("/auth/password-login"), {
        timeout: resolveTimeout(30_000),
      }),
      form.locator("button[type='submit']").click(),
    ]);
    expect(
      attempt.status(),
      "Expected the Webapp to refuse the platform administrator password: the agent container must not hold it",
    ).toBe(401);
    await expect(page.locator("#root"), "Expected no page of the Webapp after a refused sign-in").toHaveCount(0);
  });

  test("administrator: a change passes from the page itself and not from a foreign page", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    test.setTimeout(resolveTimeout(300_000)); // slowest step: the first load of the Webapp
    await shared.signIn(page);
    const own = await page.evaluate(async (path) => (await fetch(path, { method: "POST" })).status, OPEN_WRITE);
    expect(own, "a change from the address the browser opened").toBe(200);
    const foreign = await apiFetchOnion(page.request, `${shared.env.baseUrl}${OPEN_WRITE}`, {
      headers: { Origin: "https://foreign.example" },
      maxRedirects: 0,
      method: "POST",
      timeout: resolveTimeout(30_000),
    });
    expect(foreign.status(), "a change a foreign page sends with the session of the browser").toBe(403);
  });

  test("biber: an account outside the administrator and the MCP group does not get through the gate", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    skipUnlessServiceEnabled("sso");
    await forgetSessions(page.context());
    await gotoOnion(page, `${shared.env.baseUrl}/`);
    await expect(page.locator("#kc-form-login")).toBeVisible({ timeout: resolveTimeout(60_000) });
    const [callback] = await Promise.all([
      page.waitForResponse((response) => new URL(response.url()).pathname === "/oauth2/callback", {
        timeout: resolveTimeout(120_000),
      }),
      performKeycloakLoginForm(page, shared.env.biberUsername, shared.env.biberPassword),
    ]);
    expect(callback.status(), "the gate must refuse the account").toBe(403);
    await expect(page.locator("#root, .provider-list"), "neither the Webapp nor its sign-in may show").toHaveCount(0);
    const again = await apiGetOnion(page.request, `${shared.env.baseUrl}/login`, {
      maxRedirects: 0,
      timeout: resolveTimeout(30_000),
    });
    expect(REFUSED, "the refused account must not reach the sign-in page either").toContain(again.status());
  });

  test("administrator: sign-in, talk, the talk again after a reload, sign-out", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    skipUnlessServiceEnabled("litellm");
    test.setTimeout(resolveTimeout(600_000)); // slowest step: two waits for the answer of the model
    const field = await shared.signIn(page);
    const words = `Say hello ${Date.now()}`;
    await field.fill(words);
    await expect(page.locator(`${shared.COMPOSER} button[aria-label='Send']`)).toBeEnabled({
      timeout: resolveTimeout(60_000),
    });
    await field.press("Enter");
    const answer = page.locator(ASSISTANT).last();
    await expect(answer, "the answer must appear without a reload").toHaveText(/^(?!\s*Waiting for )[\s\S]*\S/, {
      timeout: resolveTimeout(TALK_TIMEOUT_MS),
    });
    await expect(page.locator(`${shared.COMPOSER} button[aria-label='Stop']`)).toHaveCount(0, {
      timeout: resolveTimeout(TALK_TIMEOUT_MS),
    });
    const said = withoutSpace(await answer.innerText());

    await page.reload();
    await expect(page.locator(PERSON).filter({ hasText: words })).toBeVisible({ timeout: resolveTimeout(120_000) });
    await expect
      .poll(async () => withoutSpace(await page.locator(ASSISTANT).last().innerText()), {
        message: "the answer must still be there after the reload",
        timeout: resolveTimeout(60_000),
      })
      .toContain(said);

    await gotoOnion(page, `${shared.env.baseUrl}/#/settings?tab=gateway`);
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.locator(".provider-list"), "the sign-in page must follow the sign-out").toBeVisible({
      timeout: resolveTimeout(60_000),
    });
  });

  test("administrator: a file of 16 MiB and a picture arrive", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    test.setTimeout(resolveTimeout(420_000)); // slowest step: two uploads
    await shared.signIn(page);
    expect(
      await attach(page, { name: "large.bin", mimeType: "application/octet-stream", buffer: Buffer.alloc(FILE_BYTES, 1) }),
      "the file",
    ).toBe(200);
    expect(await attach(page, { name: "dot.png", mimeType: "image/png", buffer: PICTURE }), "the picture").toBe(200);
  });

  test("administrator: the page may ask for the microphone and stays on this platform", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    test.setTimeout(resolveTimeout(300_000)); // slowest step: the first load of the Webapp
    const reached = new Set();
    const forbidden = [];
    page.on("response", (response) => {
      reached.add(hostOf(response.url()));
      if (/microphone=\(\)/.test(response.headers()["permissions-policy"] ?? "")) forbidden.push(response.url());
    });
    await shared.openSignIn(page);
    const named = await page.evaluate(() => [...document.querySelectorAll("link[href], script[src]")].map((node) => node.href || node.src));
    expect(named.map(hostOf).filter((host) => !isOwnHost(shared, host)), "hosts the sign-in page names").toEqual([]);

    await shared.signIn(page);
    await page.waitForLoadState("networkidle");
    expect([...reached].filter((host) => !isOwnHost(shared, host)), "hosts the page reached").toEqual([]);
    expect(forbidden, "no header may forbid the microphone").toEqual([]);
  });

  test("guest: with the web UI off the subdomain root serves no Webapp and the API still answers", async ({ request }) => {
    skipUnlessServiceDisabled("webui");
    const base = shared.env.baseUrl;
    const timeout = resolveTimeout(30_000);

    const root = await apiGetOnion(request, `${base}/`, { maxRedirects: 0, timeout });
    expect(
      isServiceEnabled("sso") ? [301, 302, 303, 307, 308] : [404],
      "Expected the root to answer as the API server does: a redirect to the identity provider behind the OAuth2 proxy, 404 without it",
    ).toContain(root.status());
    expect(await root.text(), "Expected no Webapp document on the root").not.toContain('id="root"');
  });

  test("administrator: with the web UI on or off the API opens with its key and only with it", async ({ request }) => {
    const models = `${shared.env.baseUrl}/v1/models`;
    const timeout = resolveTimeout(30_000);
    const anonymous = await apiGetOnion(request, models, { timeout });
    expect(anonymous.status(), "Expected /v1/models without the bearer key to be refused").toBe(401);
    const authenticated = await apiGetOnion(request, models, {
      headers: { Authorization: `Bearer ${shared.env.apiServerKey}` },
      timeout,
    });
    expect(authenticated.status(), "Expected /v1/models with the bearer key to answer").toBe(200);
  });
};
