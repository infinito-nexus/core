const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");

exports.register = function (shared) {
  test("administrator: Nod lists the n8n of the platform as connected after the deploy", async ({ page }) => {
    skipUnlessServiceEnabled("n8n");
    test.setTimeout(resolveTimeout(180_000)); // Keycloak round trip of the gate
    await shared.signIn(page, shared.owner());
    const response = await shared.fetchApi(page, "/api/apps");
    expect(response.status(), "Nod must list its apps").toBe(200);
    const connections = (await response.json()).filter(({ slug, status }) => slug === "n8n" && status !== "disconnected");
    expect(
      connections.map(({ status }) => status),
      "the deploy must leave exactly one n8n connection, and Nod must not ask for a new sign-in",
    ).toEqual(["connected"]);
  });
};
