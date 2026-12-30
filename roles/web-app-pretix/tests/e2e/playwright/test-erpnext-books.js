const { test, expect, request } = require("@playwright/test");

const { decodeDotenvQuotedValue, gotoOnion, requireDotenvValue } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { openShop } = require("./_shop");
const { env, withBiberControlSession, withBiberInGroup } = require("./test-rbac-teams");
const { resolveTimeout } = require("./timeouts");

test.use({ ignoreHTTPSErrors: true });

const SYNC_WAIT = 180_000;
const INVOICE = "resource/Sales Invoice";
const FIELDS = ["name", "docstatus", "grand_total", "total_taxes_and_charges", "is_return", "return_against", "customer", "pretix_order"];

/**
 * Args:
 *   key: an API key and its secret, as ERPNext reads them.
 * Returns:
 *   a function that sends one request below `/api/` and returns the JSON of its answer, and one that ends the session.
 */
async function openErpnext(key) {
  const address = requireDotenvValue(process.env.ERPNEXT_BASE_URL, "ERPNEXT_BASE_URL").replace(/\/$/, "");
  const context = await request.newContext({ ignoreHTTPSErrors: true, extraHTTPHeaders: { Authorization: `token ${key}` } });
  const send = async (method, path, data) => {
    const answer = await context.fetch(`${address}/api/${path}`, { method, data, timeout: resolveTimeout(60_000) });
    expect(answer.ok(), `${method} ${path}: HTTP ${answer.status()}`).toBe(true);
    return answer.json();
  };
  return { send, close: () => context.dispose() };
}

/**
 * Args:
 *   work: gets the desk of a person who keeps the books and may book an invoice.
 */
async function withBookkeeper(work) {
  const both = decodeDotenvQuotedValue(process.env.ERPNEXT_API_KEY_SECRET);
  const bot = await openErpnext(`${both.slice(0, both.length / 2)}:${both.slice(both.length / 2)}`);
  const user = `books-${Date.now()}@example.org`;
  const roles = ["Sales Master Manager", "Accounts Manager"].map((role) => ({ role }));
  await bot.send("POST", "resource/User", { email: user, first_name: "Books", send_welcome_email: 0, roles });
  const { message } = await bot.send("POST", "method/frappe.core.doctype.user.user.generate_keys", { user });
  const { send, close } = await openErpnext(`${message.api_key}:${message.api_secret}`);
  const list = async (path, fields, filters) => {
    const query = new URLSearchParams({ fields: JSON.stringify(fields), filters: JSON.stringify(filters), order_by: "creation asc" });
    return (await send("GET", `${path}?${query}`)).data;
  };
  try {
    await work({
      documents: (order) => list(INVOICE, FIELDS, [["pretix_order", "like", `${order}%`]]),
      book: (name) => send("PUT", `${INVOICE}/${encodeURIComponent(name)}`, { docstatus: 1 }),
      notes: async (name) => {
        const { docinfo } = await send("GET", `method/frappe.desk.form.load.getdoc?${new URLSearchParams({ doctype: "Sales Invoice", name })}`);
        return docinfo.comments.map(({ content }) => content).join("\n");
      },
      ensureCustomer: async (name) => {
        if ((await list("resource/Customer", ["name"], [["name", "=", name]])).length === 0) {
          await send("POST", "resource/Customer", { customer_name: name, customer_type: "Individual" });
        }
      },
    });
  } finally {
    await close();
    await bot.send("DELETE", `resource/User/${encodeURIComponent(user)}`);
    await bot.close();
  }
}

async function arrives(ask, count, message) {
  let found;
  await expect
    .poll(
      async () => {
        found = await ask();
        return found.length;
      },
      { timeout: resolveTimeout(SYNC_WAIT), intervals: [resolveTimeout(5_000)], message },
    )
    .toBe(count);
  return found.at(-1);
}

test("erpnext books: a paid order is one draft, a person books it, and a cancelled order becomes a draft of a credit note", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  skipUnlessServiceEnabled("nodered");
  skipUnlessServiceEnabled("erpnext");
  test.skip(process.env.ERPNEXT_SYNC_ENABLED !== "true", "ERPNEXT_SYNC_ENABLED is not true");
  test.setTimeout(resolveTimeout(5 * SYNC_WAIT));
  const slug = `books${Date.now()}`;
  const customer = decodeDotenvQuotedValue(process.env.ERPNEXT_SYNC_CUSTOMER);

  await withBiberInGroup(browser, env.organizerGroupPath, () =>
    withBiberControlSession(browser, (page) =>
      withBookkeeper(async (books) => {
        await books.ensureCustomer(customer);
        await gotoOnion(page, `${env.baseUrl}/control/settings`);
        const event = await (await openShop(page, env.organizerSlug)).open(slug);
        const [booked, open] = [await event.buy(2), await event.buy(1)];
        const [first, second] = [booked, open].map((code) => `${slug.toUpperCase()}-${code}`);

        await test.step("each paid order is one draft with its tax", async () => {
          const draft = await arrives(() => books.documents(first), 1, "ERPNext shows the draft of the first order");
          expect(draft).toMatchObject({ docstatus: 0, grand_total: 46, total_taxes_and_charges: 7.34, is_return: 0, customer });
          await arrives(() => books.documents(second), 1, "ERPNext shows the draft of the second order");
          await books.book(draft.name);
        });

        await test.step("a cancelled order becomes a credit note when its invoice is booked, and a note when it is not", async () => {
          await event.cancel(booked);
          await event.cancel(open);
          const credit = await arrives(() => books.documents(first), 2, "ERPNext shows the draft of the credit note");
          const [invoice] = await books.documents(first);
          expect(credit).toMatchObject({ docstatus: 0, grand_total: -46, is_return: 1, return_against: invoice.name });
          expect(invoice.docstatus).toBe(1);

          const [draft, ...more] = await books.documents(second);
          await expect
            .poll(() => books.notes(draft.name), { timeout: resolveTimeout(SYNC_WAIT), intervals: [resolveTimeout(5_000)] })
            .toContain("The order is now cancelled.");
          expect(more).toEqual([]);
        });
      }),
    ),
  );
});
