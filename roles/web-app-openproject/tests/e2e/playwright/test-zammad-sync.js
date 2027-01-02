const { test, expect, request } = require("@playwright/test");

const {
  assertUnauthenticatedLanding,
  decodeDotenvJsonList,
  decodeDotenvQuotedValue,
  gotoOnion,
  inAppLogout,
  requireDotenvValue,
} = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { SYNC_WAIT, arrives, cleanUp, withProject } = require("./_sync");
const { resolveTimeout } = require("./timeouts");

const USER_MENU = "#navigation .user-menu > li.user > a";

test.use({ ignoreHTTPSErrors: true });

/**
 * Open a page of Zammad in which an agent has signed in.
 *
 * @param {import('@playwright/test').BrowserContext} context
 * @param {string} address of Zammad
 * @param {{username: string, password: string}} agent
 */
async function openZammad(context, address, agent) {
  const shown = await context.request.get(`${address}/api/v1/signshow`, { headers: { Accept: "application/json" } });
  const signin = await context.request.post(`${address}/api/v1/signin`, {
    headers: { Accept: "application/json", "X-CSRF-Token": shown.headers()["csrf-token"] },
    data: { ...agent, fingerprint: "playwright" },
  });
  expect(signin.ok(), "the agent signs in to Zammad").toBe(true);
  return context.newPage();
}

test("zammad sync: a tagged ticket becomes a work package, and its end becomes a note in the ticket", async ({ browser, page }) => {
  skipUnlessServiceEnabled("nodered");
  skipUnlessServiceEnabled("zammad");
  test.skip(process.env.ZAMMAD_SYNC_ENABLED !== "true", "ZAMMAD_SYNC_ENABLED is not true");
  test.setTimeout(resolveTimeout(5 * SYNC_WAIT)); // slowest step: waiting until a run of the sync carries the ticket or the note over
  const address = requireDotenvValue(process.env.ZAMMAD_BASE_URL, "ZAMMAD_BASE_URL").replace(/\/$/, "");
  const agent = {
    username: requireDotenvValue(process.env.ZAMMAD_AGENT_USERNAME, "ZAMMAD_AGENT_USERNAME"),
    password: decodeDotenvQuotedValue(process.env.ZAMMAD_AGENT_PASSWORD),
  };
  const [rule] = decodeDotenvJsonList(process.env.ZAMMAD_SYNC_RULES_JSON, "ZAMMAD_SYNC_RULES_JSON");
  const zammad = await request.newContext({
    ignoreHTTPSErrors: true,
    extraHTTPHeaders: { Authorization: `Basic ${Buffer.from(`${agent.username}:${agent.password}`).toString("base64")}` },
  });
  const secret = "Only for the people of the help desk";
  const tickets = [];
  const add = async (title, tags) => {
    const article = { subject: title, body: secret, type: "note", internal: false };
    const made = await zammad.post(`${address}/api/v1/tickets`, { data: { title, group: "Users", customer: agent.username, tags, article } });
    expect(made.ok(), `the ticket ${title} is made`).toBe(true);
    const ticket = await made.json();
    tickets.push(ticket.id);
    return ticket;
  };
  const remove = async (id) => {
    const answer = await zammad.delete(`${address}/api/v1/tickets/${id}`);
    if (!answer.ok() && answer.status() !== 404) throw new Error(`DELETE ticket ${id}: HTTP ${answer.status()}`);
  };
  const articles = async (id) => (await zammad.get(`${address}/api/v1/ticket_articles/by_ticket/${id}`)).json();

  const title = `Tagged ${Date.now()}`;
  const other = `Not tagged ${Date.now()}`;

  const check = async (openproject) => {
    await add(other, "");
    const ticket = await add(title, rule.tag);
    let made;

    await test.step("the ticket is one work package with a link and without the words of the customer", async () => {
      made = await arrives(openproject.items, (entry) => entry.subject === title, "OpenProject shows the ticket");
      const subjects = (await openproject.items()).map(({ subject }) => subject);
      expect(subjects.filter((subject) => subject === title)).toHaveLength(1);
      expect(subjects).not.toContain(other);
      expect(made.description.raw).toContain(`${address}/#ticket/zoom/${ticket.id}`);
      expect(made.description.raw).not.toContain(secret);
      await gotoOnion(openproject.page, openproject.addressOf(made.id));
      await expect(openproject.page.locator("body")).toContainText(title, { timeout: resolveTimeout(60_000) });
    });

    await test.step("the closed work package puts an internal note into the ticket, which stays open", async () => {
      const { lockVersion } = await openproject.item(made.id);
      await openproject.change(made.id, lockVersion, openproject.status("Closed"));
      const note = await arrives(() => articles(ticket.id), (entry) => entry.internal, "Zammad shows the note");
      expect(note.body).toContain(openproject.addressOf(made.id));
      const held = await (await zammad.get(`${address}/api/v1/tickets/${ticket.id}?expand=true`)).json();
      expect(held.state).toBe("new");
      const context = await browser.newContext({ ignoreHTTPSErrors: true });
      try {
        const right = await openZammad(context, address, agent);
        await gotoOnion(right, `${address}/#ticket/zoom/${ticket.id}`);
        await expect(right.locator("body")).toContainText(`work_packages/${made.id}`, { timeout: resolveTimeout(60_000) });
        await right.locator(USER_MENU).click({ timeout: resolveTimeout(30_000) });
        await inAppLogout(right);
        await assertUnauthenticatedLanding(right, address);
      } finally {
        await context.close();
      }
    });
  };

  try {
    await withProject(page, rule.project, async (openproject) => {
      try {
        await check(openproject);
      } finally {
        await Promise.all(tickets.map((id) => cleanUp(`the ticket ${id}`, () => remove(id))));
        await openproject.clear(({ subject }) => [title, other].includes(subject));
      }
    });
  } finally {
    await zammad.dispose();
  }
});
