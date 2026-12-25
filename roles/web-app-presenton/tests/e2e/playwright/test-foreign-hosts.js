const { test, expect } = require("@playwright/test");
const { isServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { assertCspResponseHeader, gotoOnion } = require("./personas");
const { env, signIn, watchForeignHosts } = require("./_shared");

const SETTINGS = { path: "/settings", content: (page) => page.getByText("Text Generation Settings") };
const NEEDS_A_MODEL = [
  { path: "/upload", content: (page) => page.locator("textarea") },
  { path: "/dashboard", content: (page) => page.getByRole("heading", { name: "Dashboard" }) },
  { path: "/templates", content: (page) => page.getByRole("heading", { name: "Templates" }) },
];

test.use({ ignoreHTTPSErrors: true });

test("administrator: no page asks a foreign host", async ({ page }) => {
  test.setTimeout(resolveTimeout(240_000)); // slowest step: the Keycloak round trip, then four full page loads
  const foreignHosts = watchForeignHosts(page.context());
  await signIn(page, env.adminUsername, env.adminPassword);

  const hasModel = isServiceEnabled("mock") || isServiceEnabled("litellm");
  for (const { path, content } of hasModel ? [SETTINGS, ...NEEDS_A_MODEL] : [SETTINGS]) {
    const response = await gotoOnion(page, `${env.appBaseUrl}${path}`, { waitUntil: "load" });
    await expect(content(page).first(), `${path} must show its content`).toBeVisible({ timeout: resolveTimeout(30_000) });
    expect(new URL(page.url()).pathname, `${path} must not lead elsewhere`).toBe(path);
    assertCspResponseHeader(response, path);
    expect(foreignHosts(), `${path} must ask the platform alone`).toEqual([]);
  }
});

test("administrator: a picture from a foreign host does not load", async ({ page }) => {
  test.setTimeout(resolveTimeout(120_000)); // slowest step: the Keycloak round trip
  await signIn(page, env.adminUsername, env.adminPassword);

  const refusedBy = await page.evaluate(
    ({ address, grace }) =>
      new Promise((resolve) => {
        document.addEventListener("securitypolicyviolation", (event) => resolve(`${event.disposition} ${event.effectiveDirective}`));
        const picture = new Image();
        picture.onload = picture.onerror = () => setTimeout(resolve, grace, "nobody");
        picture.src = address;
      }),
    { address: "https://pictures.invalid/one.png", grace: resolveTimeout(1_000) },
  );
  expect(refusedBy, "the policy must stop the picture before the browser asks for it").toBe("enforce img-src");
});
