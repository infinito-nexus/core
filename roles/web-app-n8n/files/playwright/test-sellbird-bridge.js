const crypto = require("node:crypto");
const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { decodeDotenvQuotedValue } = require("./personas");

const webhookSecret = decodeDotenvQuotedValue(process.env.SELLBIRD_E2E_WEBHOOK_SECRET);
const bridgeBearer = decodeDotenvQuotedValue(process.env.SELLBIRD_E2E_BRIDGE_BEARER);
const crmUser = decodeDotenvQuotedValue(process.env.SELLBIRD_E2E_CRM_USER);
const espocrmBaseUrl = decodeDotenvQuotedValue(process.env.ESPOCRM_BASE_URL).replace(/\/+$/, "");

/**
 * Return the headers and body of one signed Sellbird delivery.
 *
 * Args:
 *   secret: the user's webhook secret.
 *   event: the Sellbird event.
 */
function signed(secret, event) {
  const body = JSON.stringify(event);
  const timestamp = Math.floor(Date.now() / 1000);
  const digest = crypto.createHmac("sha256", secret).update(`${timestamp}.${body}`).digest("hex");
  return {
    body,
    headers: {
      "content-type": "application/json",
      "sellbird-event": event.type,
      "sellbird-delivery": crypto.randomUUID(),
      "sellbird-signature": `t=${timestamp},v1=${digest}`,
    },
  };
}

exports.register = function (shared) {
  test("sellbird bridge: a signed lead.created lands in EspoCRM tagged source=sellbird, an unsigned post is refused", async ({ page }) => {
    shared.skipUnlessServiceEnabled("sellbird_bridge");
    test.setTimeout(resolveTimeout(180_000));

    expect(webhookSecret, "SELLBIRD_E2E_WEBHOOK_SECRET must be set").toBeTruthy();
    expect(bridgeBearer, "SELLBIRD_E2E_BRIDGE_BEARER must be set").toBeTruthy();
    expect(crmUser, "services.sellbird_bridge.e2e_crm_users.espocrm must name the test identity's EspoCRM user").toBeTruthy();
    expect(espocrmBaseUrl, "ESPOCRM_BASE_URL must be set").toBeTruthy();

    const endpoint = `${shared.env.n8nBaseUrl}/webhook/sellbird/events/espocrm`;
    const email = `sellbird-e2e-${Date.now()}@example.org`;
    const event = {
      type: "lead.created",
      data: { person: { id: `e2e-${Date.now()}`, name: "Ada Lovelace", email, company: "Analytical Engines" } },
    };

    const unsigned = await page.request.post(endpoint, {
      data: JSON.stringify(event),
      headers: { "content-type": "application/json", "sellbird-delivery": crypto.randomUUID() },
      failOnStatusCode: false,
    });
    expect(unsigned.status(), "an unsigned delivery must be refused before it reaches the CRM").toBe(401);

    const delivery = signed(webhookSecret, event);
    const accepted = await page.request.post(endpoint, {
      data: delivery.body,
      headers: delivery.headers,
      failOnStatusCode: false,
    });
    expect(accepted.status(), `the signed delivery must be accepted (${await accepted.text()})`).toBeLessThan(300);

    const authorization = Buffer.from(`${shared.env.adminUsername}:${shared.env.adminPassword}`).toString("base64");
    const query = new URLSearchParams({
      "where[0][type]": "equals",
      "where[0][attribute]": "emailAddress",
      "where[0][value]": email,
      select: "emailAddress,description,assignedUserId",
    });
    await expect
      .poll(
        async () => {
          const response = await page.request.get(`${espocrmBaseUrl}/api/v1/Lead?${query}`, {
            headers: { "espo-authorization": authorization, accept: "application/json" },
            failOnStatusCode: false,
          });
          const body = response.ok() ? await response.json() : {};
          const lead = (body.list || [])[0];
          return lead ? { tagged: String(lead.description).includes("source=sellbird"), assignee: lead.assignedUserId } : null;
        },
        { timeout: resolveTimeout(60_000) }
      )
      .toEqual({ tagged: true, assignee: crmUser });

    const optout = `${shared.env.n8nBaseUrl}/webhook/sellbird/optout/espocrm`;
    const refused = await page.request.get(optout, { failOnStatusCode: false });
    expect(refused.status(), "the opt-out list must be refused without the bearer").toBe(401);
    const pulled = await page.request.get(optout, {
      headers: { authorization: `Bearer ${bridgeBearer}` },
      failOnStatusCode: false,
    });
    expect(pulled.status(), "the test identity's bearer must read the opt-out list").toBe(200);
    const lists = await pulled.json();
    expect(Array.isArray(lists.addresses) && Array.isArray(lists.domains), "the opt-out answer must carry addresses and domains").toBe(true);
  });
};
