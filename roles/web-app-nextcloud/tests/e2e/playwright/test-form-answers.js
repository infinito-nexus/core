const { test, expect, request } = require("@playwright/test");

const { answer, formsOf } = require("./_form");
const { decodeDotenvJsonList, decodeDotenvQuotedValue, gotoOnion, requireDotenvValue } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const SYNC_WAIT = 180_000;

/** Lets the sync see the new form, because answers from before that stay in Nextcloud. */
const SEEN_AFTER = 75_000;

/**
 * Args:
 *   base: the address of the application the answers go to, from the environment.
 *   forms: the forms of the settings of the sync, from the environment.
 *   headers: what the sync signs in with.
 * Returns:
 *   the first form of the settings, a function that asks the application, and one that ends the session.
 */
async function openPartner(base, forms, headers) {
  const context = await request.newContext({ ignoreHTTPSErrors: true, extraHTTPHeaders: headers });
  const address = requireDotenvValue(base, "the address of the application").replace(/\/$/, "");
  const ask = async (path, data) => {
    const response = await context.fetch(`${address}/api/v1/${path}`, { method: data ? "POST" : "GET", data, timeout: resolveTimeout(60_000) });
    expect(response.ok(), `${path}: HTTP ${response.status()}`).toBe(true);
    return response.json();
  };
  return { form: decodeDotenvJsonList(forms, "the forms of the sync")[0], ask, close: () => context.dispose() };
}

async function arrives(ask, message) {
  let found;
  await expect
    .poll(
      async () => {
        found = await ask();
        return found.length;
      },
      { timeout: resolveTimeout(SYNC_WAIT), intervals: [resolveTimeout(5_000)], message },
    )
    .toBe(1);
  return found[0];
}

exports.register = function (shared) {
  const { nextcloudBaseUrl } = shared.env;

  async function answered(browser, form, account, texts, work) {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    const page = await context.newPage();
    try {
      await shared.loginToStandaloneNextcloud(page);
      await gotoOnion(page, new URL("apps/forms/", nextcloudBaseUrl).toString());
      const forms = formsOf(page, nextcloudBaseUrl);
      const made = await forms.make(form, requireDotenvValue(account, "the account of the sync"));
      try {
        await page.waitForTimeout(resolveTimeout(SEEN_AFTER));
        await answer(browser, made, texts);
        await work();
      } finally {
        await forms.clear(form.title);
      }
      await shared.logoutStandaloneNextcloud(page);
    } finally {
      await context.close();
    }
  }

  test("form answers: what a visitor writes into a form is one ticket in Zammad", async ({ browser }) => {
    skipUnlessServiceEnabled("nodered");
    skipUnlessServiceEnabled("zammad");
    test.skip(process.env.ZAMMAD_SYNC_ENABLED !== "true", "ZAMMAD_SYNC_ENABLED is not true");
    test.setTimeout(resolveTimeout(3 * SYNC_WAIT));
    const zammad = await openPartner(process.env.ZAMMAD_BASE_URL, process.env.ZAMMAD_SYNC_FORMS_JSON, {
      Authorization: `Token token=${decodeDotenvQuotedValue(process.env.ZAMMAD_SYNC_TOKEN)}`,
    });
    const { title, mail, text } = zammad.form.fields;
    const stamp = Date.now();
    const texts = { [title]: `Broken lamp ${stamp}`, [mail]: `visitor-${stamp}@example.org`, [text[0]]: "It went dark at noon" };

    await answered(browser, zammad.form, process.env.ZAMMAD_SYNC_ACCOUNT, texts, async () => {
      const condition = { "ticket.title": { operator: "is", value: texts[title] } };
      const ticket = await arrives(() => zammad.ask("tickets/search", { condition, expand: true }), "Zammad shows the ticket");
      expect(ticket).toMatchObject({ group: zammad.form.group, customer: texts[mail] });
      const [message] = await zammad.ask(`ticket_articles/by_ticket/${ticket.id}`);
      expect(message.body).toContain(texts[text[0]]);
      expect(message.type).toBe("note");
    });
    await zammad.close();
  });

  test("form answers: what a visitor writes into a form is one contact in EspoCRM", async ({ browser }) => {
    skipUnlessServiceEnabled("nodered");
    skipUnlessServiceEnabled("espocrm");
    test.skip(process.env.ESPOCRM_SYNC_ENABLED !== "true", "ESPOCRM_SYNC_ENABLED is not true");
    test.setTimeout(resolveTimeout(3 * SYNC_WAIT));
    const espocrm = await openPartner(process.env.ESPOCRM_BASE_URL, process.env.ESPOCRM_SYNC_FORMS_JSON, {
      "X-Api-Key": decodeDotenvQuotedValue(process.env.ESPOCRM_SYNC_TOKEN),
    });
    const { firstName, lastName, emailAddress } = espocrm.form.fields;
    const stamp = Date.now();
    const texts = { [firstName]: "Dora", [lastName]: `Visitor${stamp}`, [emailAddress]: `dora-${stamp}@example.org` };

    await answered(browser, espocrm.form, process.env.ESPOCRM_SYNC_ACCOUNT, texts, async () => {
      const query = new URLSearchParams({
        select: "firstName,lastName,description",
        "where[0][type]": "equals",
        "where[0][attribute]": "emailAddress",
        "where[0][value]": texts[emailAddress],
      });
      const contact = await arrives(async () => (await espocrm.ask(`Contact?${query}`)).list, "EspoCRM shows the contact");
      expect(contact).toMatchObject({ firstName: "Dora", lastName: texts[lastName] });
      expect(contact.description).toContain(texts[emailAddress]);
    });
    await espocrm.close();
  });
};
